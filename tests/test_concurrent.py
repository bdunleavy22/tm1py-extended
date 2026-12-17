"""Tests for ConcurrentTM1Service against a fake TM1 service."""
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from TM1py.Exceptions import TM1pyWriteFailureException

from tm1py_extended import errors, generate_stub
from tm1py_extended.concurrent_service import ConcurrentTM1Service

CALL_SECONDS = 0.5


class Recorder:
    """Records (seconds since start, event, thread) for each fake call."""

    def __init__(self):
        self.start = time.perf_counter()
        self.events = []
        self.lock = threading.Lock()

    def log(self, event):
        with self.lock:
            self.events.append((time.perf_counter() - self.start, event, threading.current_thread().name))

    def names(self):
        return [e for _, e, _ in self.events]

    def time_of(self, event):
        return next(t for t, e, _ in self.events if e == event)


class FakeService:
    """Mimics TM1Service: takes connection settings, has cubes/processes/cells, logs out."""
    last = None

    def __init__(self, **config):
        self.config = config
        self.rec = Recorder()
        self.logged_out = False
        rec = self.rec

        class Cubes:
            def get_all_names(self):
                rec.log("get_all_names start"); time.sleep(CALL_SECONDS); rec.log("get_all_names end")
                return ["c0", "c1", "c2", "Sales"]

            def get_dimension_names(self, cube):
                rec.log(f"get_dimension_names {cube} start"); time.sleep(CALL_SECONDS)
                return [f"{cube}_d0", f"{cube}_d1", f"{cube}_d2"]

            def get(self, cube_name):
                return SimpleNamespace(name=cube_name)

        class Processes:
            def execute_with_return(self, name):
                rec.log(f"execute {name} start"); time.sleep(CALL_SECONDS); rec.log(f"execute {name} end")
                if name == "broken":
                    raise RuntimeError("process failed")
                return True, "CompletedSuccessfully", None

        class Cells:
            def write_values(self, cube, cells):
                rec.log("write start"); time.sleep(CALL_SECONDS); rec.log("write end")

            def write(self, cube, cells):
                raise TM1pyWriteFailureException(statuses=["Aborted"], error_log_files=["TM1ProcessError_1.log"])

        self.cubes, self.processes, self.cells = Cubes(), Processes(), Cells()
        FakeService.last = self

    def logout(self):
        self.logged_out = True

    def __exit__(self, exc_type, exc, tb):
        self.exited_with = exc
        self.logout()


def connect(max_workers=30):
    return ConcurrentTM1Service(service_class=FakeService, max_workers=max_workers)


def test_rejects_bad_settings():
    try:
        ConcurrentTM1Service(service_class=FakeService, max_workers=0)
        raise AssertionError("accepted max_workers=0")
    except ValueError:
        pass


def test_pool_size_matches_max_workers():
    with ConcurrentTM1Service(service_class=FakeService, max_workers=7, user="u"):
        assert FakeService.last.config == {"user": "u", "connection_pool_size": 7}


def test_dependent_waits_and_independent_overlaps():
    with connect() as tm1:
        cube_name = tm1.cubes.get_all_names()[3]
        dim_name = tm1.cubes.get_dimension_names(cube_name)[2]
        result = tm1.processes.execute_with_return("server_process")
        assert dim_name.result() == "Sales_d2"
        assert result.result()[1] == "CompletedSuccessfully"
    rec = FakeService.last.rec
    assert rec.time_of("execute server_process start") < 0.1, "independent call should start at once"
    assert rec.time_of("get_dimension_names Sales start") >= rec.time_of("get_all_names end")


def test_calls_start_before_result_is_requested():
    with connect() as tm1:
        tm1.processes.execute_with_return("p")
        time.sleep(0.1)
        assert "execute p start" in FakeService.last.rec.names()


def test_calls_run_without_result():
    with connect() as tm1:
        tm1.processes.execute_with_return("cleanup")
    assert "execute cleanup end" in FakeService.last.rec.names()


def test_each_call_runs_once():
    with connect() as tm1:
        names = tm1.cubes.get_all_names()
        first, last = names[0], names[3]
        for _ in range(3):
            names.result(); first.result(); last.result()
    assert FakeService.last.rec.names().count("get_all_names start") == 1


def test_identical_calls_both_run():
    with connect() as tm1:
        tm1.processes.execute_with_return("same")
        tm1.processes.execute_with_return("same")
    assert FakeService.last.rec.names().count("execute same start") == 2


def test_after_enforces_order():
    with connect() as tm1:
        write = tm1.cells.write_values("Sales", {})
        tm1.after([write], tm1.processes.execute_with_return, "report")
    rec = FakeService.last.rec
    assert rec.time_of("execute report start") >= rec.time_of("write end")


def test_exit_waits_and_logs_out():
    with connect() as tm1:
        tm1.processes.execute_with_return("slow")
    service = FakeService.last
    assert "execute slow end" in service.rec.names()
    assert service.logged_out


def test_unretrieved_error_raised_on_exit_and_passed_to_dependents():
    try:
        with connect() as tm1:
            failed = tm1.processes.execute_with_return("broken")
            dependent = tm1.cubes.get_dimension_names(failed)
        raise AssertionError("no error raised on exit")
    except ExceptionGroup as group:
        assert len(group.exceptions) == 1 and str(group.exceptions[0]) == "process failed"
    assert not any(e.startswith("get_dimension_names") for e in FakeService.last.rec.names())
    assert FakeService.last.logged_out
    try:
        dependent.result()
        raise AssertionError("dependent did not fail")
    except RuntimeError:
        pass


def _line_of(text):
    """Return the line number in this file of the line containing text."""
    lines = Path(__file__).read_text().splitlines()
    return next(i for i, line in enumerate(lines, 1) if text in line and "_line_of" not in line)


def _traceback_lines(exc):
    """Return (file, line, function) for each traceback entry of exc."""
    return [(f.filename, f.lineno, f.name) for f in traceback.extract_tb(exc.__traceback__)]


def test_traceback_shows_where_failing_task_was_created():
    try:
        with connect() as tm1:
            names = tm1.cubes.get_all_names()
            bad = names[99]  # failing index
            dims = tm1.cubes.get_dimension_names(bad)
        raise AssertionError("no error raised on exit")
    except ExceptionGroup as group:
        [exc] = group.exceptions
    assert isinstance(exc, IndexError)
    me = test_traceback_shows_where_failing_task_was_created.__name__
    assert _traceback_lines(exc) == [(__file__, _line_of("# failing index"), me)]
    try:
        dims.result()  # dims result
        raise AssertionError("dims did not fail")
    except IndexError as again:
        lines = _traceback_lines(again)
    assert lines[0] == (__file__, _line_of("# dims result"), me)
    assert lines[-1] == (__file__, _line_of("# failing index"), me)
    assert all(name == "result" for file, _, name in lines[1:-1])  # only Task.result in between


def test_failed_call_traceback_shows_its_line_and_the_service_frame():
    with connect() as tm1:
        failed = tm1.processes.execute_with_return("broken")  # broken call
        try:
            failed.result()
            raise AssertionError("no error")
        except RuntimeError as exc:
            lines = _traceback_lines(exc)
    assert (__file__, _line_of("# broken call"), "test_failed_call_traceback_shows_its_line_and_the_service_frame") in lines
    assert lines[-1][2] == "execute_with_return"  # the fake service's frame is kept


def test_retrieved_error_not_raised_again():
    with connect() as tm1:
        failed = tm1.processes.execute_with_return("broken")
        try:
            failed.result()
        except RuntimeError:
            pass


def test_max_workers_caps_concurrency():
    with connect(max_workers=2) as tm1:
        start = time.perf_counter()
        for t in [tm1.processes.execute_with_return(f"p{i}") for i in range(6)]:
            t.result()
        elapsed = time.perf_counter() - start
    threads = {thread for _, e, thread in FakeService.last.rec.events if e.endswith("start")}
    assert len(threads) == 2
    assert 3 * CALL_SECONDS - 0.05 < elapsed < 3 * CALL_SECONDS + 0.4


def test_independent_calls_all_run_at_once():
    with connect(max_workers=30) as tm1:
        start = time.perf_counter()
        for t in [tm1.processes.execute_with_return(f"p{i}") for i in range(20)]:
            t.result()
        elapsed = time.perf_counter() - start
    assert elapsed < CALL_SECONDS + 0.4


def test_chain_does_not_freeze_with_one_worker():
    with connect(max_workers=1) as tm1:
        cube_name = tm1.cubes.get_all_names()[3]
        dims = tm1.cubes.get_dimension_names(cube_name)
        report = tm1.after([dims], tm1.processes.execute_with_return, "report")
        assert report.result()[0] is True


def test_gather_returns_values_and_waits_for_all():
    with connect() as tm1:
        cube_name = tm1.cubes.get_all_names()[3]
        dim_name = tm1.cubes.get_dimension_names(cube_name)[2]
        tm1.processes.execute_with_return("cleanup")
        cube_name, dim_name = tm1.gather(cube_name, dim_name)
        assert (cube_name, dim_name) == ("Sales", "Sales_d2")
        assert "execute cleanup end" in FakeService.last.rec.names()
        assert tm1.gather(tm1.cubes.get_all_names()[0]) == "c0"
        assert tm1.gather() == ()


def test_gather_raises_errors_once():
    with connect() as tm1:
        tm1.processes.execute_with_return("broken")
        try:
            tm1.gather()
            raise AssertionError("no error raised")
        except ExceptionGroup as group:
            assert str(group.exceptions[0]) == "process failed"
    # leaving the block did not raise the same error again


def test_gather_rejects_non_tasks():
    with connect() as tm1:
        try:
            tm1.gather("Sales")
            raise AssertionError("accepted a non-Task")
        except TypeError:
            pass


def test_sync_is_the_service():
    with connect() as tm1:
        assert tm1.sync is FakeService.last
        assert tm1.sync.cubes.get_all_names()[3] == "Sales"
    try:
        tm1.sync
        raise AssertionError("sync after close allowed")
    except RuntimeError:
        pass


def test_closed_raises_but_finished_tasks_work():
    with connect() as tm1:
        names = tm1.cubes.get_all_names()
        method = tm1.cubes.get_dimension_names
    assert names.result()[3] == "Sales"
    assert names[3].result() == "Sales"
    for misuse in (lambda: tm1.cubes, lambda: tm1.sync, lambda: tm1.gather(),
                   lambda: method(names[3]), lambda: tm1.after([names], method, "Sales")):
        try:
            misuse()
            raise AssertionError("closed ConcurrentTM1Service accepted a call")
        except RuntimeError as exc:
            assert "closed" in str(exc)


def test_failed_start_fails_task_instead_of_hanging():
    try:
        with connect() as tm1:
            names = tm1.cubes.get_all_names()
            names.result()
            tm1._pool.shutdown()  # make the pool refuse new work
            dims = tm1.cubes.get_dimension_names(names[3])
            try:
                dims.result()
                raise AssertionError("no error")
            except RuntimeError:
                pass
            tm1.cubes.get_all_names()  # no-input call: also fails on its Task, not at the call
        raise AssertionError("no error raised on exit")
    except ExceptionGroup as group:
        assert all(isinstance(e, RuntimeError) for e in group.exceptions)


def test_task_attribute_is_a_task():
    with connect() as tm1:
        cube = tm1.cubes.get("Sales")
        assert cube.name.result() == "Sales"
        typo = cube.nme
        try:
            typo.result()
            raise AssertionError("missing attribute allowed")
        except AttributeError:
            pass


def test_task_guards():
    with connect() as tm1:
        task = tm1.cubes.get_all_names()
        other = tm1.cubes.get_all_names()
        assert task == task and task != other
        assert task in [other, task] and len({task, task, other}) == 2
        for misuse in (lambda: bool(task), lambda: list(task), lambda: task == ["c0"], lambda: task != "x"):
            try:
                misuse()
                raise AssertionError("misuse allowed")
            except TypeError:
                pass


def test_works_without_with_block():
    tm1 = connect()
    cube_name = tm1.cubes.get_all_names()[3]
    assert tm1.gather(tm1.cubes.get_dimension_names(cube_name)[2]) == "Sales_d2"
    assert tm1.sync is FakeService.last
    tm1.close()
    assert FakeService.last.logged_out


def test_close_raises_unretrieved_errors_once_and_repeats_quietly():
    tm1 = connect()
    tm1.processes.execute_with_return("broken")
    with pytest.raises(ExceptionGroup) as raised:
        tm1.close()
    assert str(raised.value.exceptions[0]) == "process failed"
    assert FakeService.last.logged_out
    tm1.close()  # already closed: does nothing


def test_close_does_not_raise_errors_gather_reported():
    tm1 = connect()
    tm1.processes.execute_with_return("broken")
    with pytest.raises(ExceptionGroup):
        tm1.gather()
    tm1.close()


def test_with_block_after_close_raises():
    tm1 = connect()
    tm1.close()
    with pytest.raises(RuntimeError, match="closed"):
        with tm1:
            pass


def test_collected_tasks_are_forgotten_but_still_work():
    tm1 = connect()
    names = tm1.cubes.get_all_names()
    first = names[0]
    tm1.gather()
    assert tm1._tasks == []
    assert first.result() == "c0" and names.result()[3] == "Sales"
    tm1.close()


# -- group() ----------------------------------------------------------------------------


def test_group_waits_for_its_calls_but_not_outside_ones():
    with connect() as tm1:
        outside = tm1.processes.execute_with_return("outside")
        with tm1.group():
            inside = tm1.cubes.get("Sales")
        assert inside._future.done()
        assert not outside._future.done()


def test_group_includes_calls_from_helper_functions_and_derived_tasks():
    def helper(tm1):
        return tm1.cubes.get_all_names()

    with connect() as tm1:
        with tm1.group() as group:
            names = helper(tm1)
            last = names[3]
        assert len(group._tasks) == 2
        assert last._future.done()


def test_group_raises_its_errors_once():
    tm1 = connect()
    with pytest.raises(ExceptionGroup) as raised:
        with tm1.group():
            tm1.processes.execute_with_return("broken")
    assert str(raised.value.exceptions[0]) == "process failed"
    tm1.close()  # not raised again


def test_group_adds_nothing_to_an_error_in_its_block():
    tm1 = connect()
    with pytest.raises(KeyError):
        with tm1.group():
            tm1.processes.execute_with_return("broken")
            raise KeyError("in block")
    with pytest.raises(ExceptionGroup):  # still unreported, so close raises it
        tm1.close()


def test_group_ignores_other_services_calls():
    with connect() as a, connect() as b:
        with a.group() as group:
            b.cubes.get("Sales")
        assert group._tasks == []


@pytest.mark.skipif(sys.version_info < (3, 14), reason="stub is generated on 3.14; older versions write unions as typing.Union")
def test_stub_is_up_to_date():
    stub = Path(generate_stub.__file__).with_name("_services.pyi").read_text(encoding="utf-8")
    assert stub == generate_stub.render(), "_services.pyi is stale; run generate_stub.py"


def test_stub_wraps_returns_and_accepts_tasks():
    stub = generate_stub.render()
    assert "    cubes: CubeServiceTasks\n" in stub
    assert ("def get_dimension_names(self, cube_name: str | Task[str], skip_sandbox_dimension: bool | Task[bool] = ..., "
            "**kwargs) -> Task[typing.List[str]]: ...") in stub
    # Bare names: PyCharm reads TM1py.Objects.Cube as the class TM1py re-exports, not the module.
    assert "from TM1py.Objects.Cube import Cube\n" in stub
    assert "    def get(self, cube_name: str | Task[str], **kwargs) -> TaskOfCube: ...\n" in stub


def test_stub_types_object_task_properties():
    stub = generate_stub.render()
    assert "class TaskOfCube(Task[Cube]):\n" in stub
    assert "    @property\n    def name(self) -> Task[str]: ...\n" in stub
    assert "    @property\n    def rules(self) -> TaskOfRules: ...\n" in stub
    assert "class TaskOfRules(Task[Rules]):\n" in stub



# -- verbose_errors ---------------------------------------------------------------------


class VerboseFakeService(FakeService):
    """FakeService with verbose_errors on, as ExtendedTM1Service sets it."""
    _verbose_errors = True
    _error_log_limit = 1


def test_failed_write_task_includes_error_logs():
    with mock.patch.object(errors, "read_process_error_log", return_value="line 1\nline 2"):
        with ConcurrentTM1Service(service_class=VerboseFakeService) as tm1:
            task = tm1.cells.write("Sales", {})
            with pytest.raises(TM1pyWriteFailureException) as raised:
                task.result()
    assert "TM1ProcessError_1.log:\nline 1" in raised.value.message
    assert "line 2" not in raised.value.message


def test_failed_write_task_unchanged_without_verbose_errors():
    with mock.patch.object(errors, "read_process_error_log") as read_log:
        with ConcurrentTM1Service(service_class=FakeService) as tm1:
            task = tm1.cells.write("Sales", {})
            with pytest.raises(TM1pyWriteFailureException):
                task.result()
    read_log.assert_not_called()


def test_exit_passes_block_error_to_inner_service():
    error = TM1pyWriteFailureException(statuses=["Aborted"], error_log_files=[])
    with pytest.raises(TM1pyWriteFailureException):
        with connect():
            raise error
    assert FakeService.last.exited_with is error
    assert FakeService.last.logged_out
