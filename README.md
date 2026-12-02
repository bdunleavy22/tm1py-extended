# tm1py-extended

Quality-of-life additions to [TM1py](https://github.com/cubewise-code/tm1py), in two classes:

- **`ExtendedTM1Service`**: a drop-in TM1py `TM1Service`.
- **`ConcurrentTM1Service`**: the same settings, but each call returns a `Task` and runs on a thread as soon as its inputs are ready.

Both add:

- [**Settings from `config.ini`**](#setup): any `TM1Service` argument, read from a section of an ini file.
- [**PAW sign-in**](#paw-sign-in): sign in through Planning Analytics Workspace in the browser (OAuth with PKCE), with the access token refreshed mid-session.
- [**Verbose TM1 errors**](#verbose-tm1-errors): when a TI-backed write fails, its process error logs are added to the exception message.
- [**Concurrent calls**](#concurrent-calls) (`ConcurrentTM1Service` only).

## Install

Needs Python 3.12+ and TM1py 2.5.0+, the first release that accepts a callable `access_token`.

If you have access to this repo, install with:

```bash
pip install "tm1py-extended[keyring] @ git+https://github.com/cubewise-na/tm1py-extended"
```

Or from a local copy:

```bash
pip install path/to/tm1py_extended
```

Optional extras:

- `[keyring]`: keep the refresh token in the OS credential store, so later runs sign in without a browser.
- `[test]`: pytest, and pandas for the stub tests.

```bash
pip install -e ".[keyring,test]"
```

## Setup

Add one section per server to `config.ini`. A section takes any `TM1Service` argument, plus this package's own settings:

```ini
[my_server]
address = tm1.example.com
port = 12354
ssl = true
user = admin
password = <password>
; optional: add process error logs to write failures, up to 20 lines per log
verbose_errors = true
error_log_limit = 20
```

Comments must be on their own line: `configparser` keeps a trailing `; comment` as part of the value.

True/false settings accept `true`/`false`, `yes`/`no`, `on`/`off` or `1`/`0`.

`config.ini` holds secrets and is excluded from git.

### PAW sign-in

To sign in through PAW instead, point `base_url` at PAW and turn on `use_paw_oauth`:

```ini
[my_paw_server]
base_url = https://<paw-host>/api/v1/tm1/<database>
use_paw_oauth = true
paw_client_id = <PAW OAuth client ID>
paw_client_secret = <PAW OAuth client secret>
```

- **`base_url`** must be PAW's API route, not TM1's own REST endpoint:
  - TM1 11 on IBM Cloud: `https://<host>/api/v1/tm1/<database>`
  - TM1 12 Planning Analytics as a Service: `https://<host>/api/<tenant>/v0/tm1/<database>`
- **`use_paw_oauth`**: `true` (or `in_memory`) keeps the refresh token for this process only; `keyring` keeps it in the OS credential store (needs the `[keyring]` extra).
- **`paw_client_secret`**:
  - **TM1 12 (PAaaS) needs it.** Without it the first sign-in works, but every token refresh fails with `invalid_client: cannot retrieve client credentials`, so a session breaks when its first access token expires. If the PAW client has no secret, register a confidential client (one with a secret).
  - TM1 11 on IBM Cloud works without it.
- **Redirect URI**: the PAW OAuth client must have `http://127.0.0.1:8000/oauth/paw/callback` registered, or set `paw_redirect_uri` to the one it has. It must use `127.0.0.1` or `[::1]` with an explicit port, not `localhost`.

The first sign-in opens a browser tab, which closes itself afterwards if the browser allows it. With `keyring`, later runs sign in without a browser until the refresh token expires.

## Use

With a `config.ini` section:

```python
from tm1py_extended import ExtendedTM1Service

with ExtendedTM1Service(config_file="config.ini", config_section="my_server") as tm1:
    print(tm1.server.get_server_name())
```

Or pass the same settings as keyword arguments:

```python
from tm1py_extended import ExtendedTM1Service

with ExtendedTM1Service(
    base_url="https://<paw-host>/api/v1/tm1/<database>",
    use_paw_oauth="keyring",  # or True for this process only
    paw_client_id="<PAW OAuth client ID>",
    paw_client_secret="<PAW OAuth client secret>",
) as tm1:
    print(tm1.server.get_server_name())
```

Any other `TM1Service` argument (e.g. `timeout`, `session_context`) can be passed the same way. When `config_file` is given, its values override keyword arguments with the same name.

### Verbose TM1 errors

Set `verbose_errors=True` (or `verbose_errors = true` in `config.ini`). When a write that runs a TI process fails (e.g. `use_blob=True` or `use_ti=True`), the process error logs are added to the exception message:

- **`ExtendedTM1Service`:** when the error leaves the `with` block.
- **`ConcurrentTM1Service`:** when the write Task fails, so the logs are there however the error reaches you.

```python
from TM1py.Exceptions import TM1pyWriteFailureException, TM1pyWritePartialFailureException

from tm1py_extended import ExtendedTM1Service

try:
    with ExtendedTM1Service(
        config_file="config.ini",
        config_section="my_server",
        verbose_errors=True,
        error_log_limit=20,  # lines per error log; omit for all
    ) as tm1:
        tm1.cells.write("Sales", {("2026", "Jan", "Revenue"): 100}, use_blob=True)
except (TM1pyWriteFailureException, TM1pyWritePartialFailureException) as error:
    print(error.message)  # TM1py's message, then each error log's file name and contents
```

### Concurrent calls

`ConcurrentTM1Service` takes the same settings plus `max_workers` (default 30), which caps concurrent calls and sets the connection pool size. Each service call returns a `Task` straight away and starts on a thread once any Tasks passed into it have finished:

```python
from tm1py_extended import ConcurrentTM1Service

with ConcurrentTM1Service(config_file="config.ini", config_section="my_server", max_workers=10) as tm1:
    names = tm1.sync.cubes.get_all_names()  # tm1.sync: plain blocking TM1py calls
    dimensions = {name: tm1.cubes.get_dimension_names(name) for name in names}  # all start at once
    tm1.gather()  # wait for every call started so far
    for name, dims in dimensions.items():
        print(name, dims.result())
```

**Chaining.** Pass a Task where a value is expected, and the call waits for it. `task[i]` and `task.attr` are Tasks too:

```python
cube = tm1.cubes.get("Sales")                       # Task of a Cube
first_dim = tm1.dimensions.get(cube.dimensions[0])  # starts once the cube arrives
rules = cube.rules                                  # Task of the cube's Rules
```

**Waiting and ordering**

- `task.result()` waits for one Task and returns its value or raises its error.
- `tm1.gather(a, b)` waits for every call started so far and returns `(a's value, b's value)`; with one Task it returns that value on its own.
- `tm1.after([write], tm1.processes.execute_with_return, "report")` starts a call only once `write` has finished, for steps that don't take each other's results.
- `tm1.sync` doesn't wait for running Tasks: call `.result()` on a background write before a sync read that depends on it.

A Task can't be used as a plain value: `if task`, `for x in task` and `task == value` raise `TypeError`. Call `.result()` first.

**Errors.** A call whose input Task failed doesn't run; it fails with the same error. Leaving the `with` block waits for every call, then raises an `ExceptionGroup` of the errors nobody retrieved with `result()` or `gather()`. Errors you've already retrieved aren't raised again. A failed Task's traceback starts at the line that created it:

```python
from TM1py.Exceptions import TM1pyRestException

from tm1py_extended import ConcurrentTM1Service

try:
    with ConcurrentTM1Service(config_file="config.ini", config_section="my_server") as tm1:
        for name in ["Sales", "Missing"]:
            tm1.cubes.get(name)
except* TM1pyRestException as group:
    for error in group.exceptions:
        print(error)
```

**Types.** `Task` is exported for your own annotations, e.g. `def total(cube: Task[Cube]) -> ...`. Type checkers and IDEs see each call's return type as a `Task` of TM1py's type, from `tm1py_extended/_services.pyi`. After upgrading TM1py, regenerate it with `python -m tm1py_extended.generate_stub`; `test_stub_is_up_to_date` fails until you do.

## Tests

```bash
pytest
```

runs the offline tests (no server needed).

```bash
pytest -m live
```

runs read-only tests once for every section in `config.ini`. Each section signs in once for the shared service; `in_memory` sections sign in once more for the concurrent test.
