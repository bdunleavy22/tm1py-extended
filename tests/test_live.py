"""Tests against each server in config.ini. Run with: pytest -m live"""

from pathlib import Path

import pytest

pytestmark = pytest.mark.live


def test_connects_and_identifies_user(tm1):
    assert tm1.server.get_server_name()
    assert tm1.whoami.name


def test_reads_through_paw_route(tm1):
    assert isinstance(tm1.cubes.get_all_names(), list)


def test_token_refreshes_mid_session(tm1):
    oauth = tm1._tm1_rest._paw_oauth
    if oauth is None:
        pytest.skip("section does not use use_paw_oauth")
    old_token = oauth.access_token()
    oauth._expires_at = 0  # force the next request to refresh
    tm1.server.get_server_name()
    assert oauth.access_token() != old_token


def test_concurrent_reads(config_section):
    from tm1py_extended import ConcurrentTM1Service

    config_file = Path(__file__).resolve().parent.parent / "config.ini"
    with ConcurrentTM1Service(config_file=str(config_file), config_section=config_section, max_workers=5) as tm1:
        names = tm1.sync.cubes.get_all_names(skip_control_cubes=True)[:5]
        dimensions = [tm1.cubes.get_dimension_names(name) for name in names]
        tm1.gather()
        assert all(isinstance(task.result(), list) for task in dimensions)
