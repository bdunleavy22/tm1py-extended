# tm1py-extended

Quality-of-life additions to [TM1py](https://github.com/cubewise-code/tm1py). This README assumes you know TM1py; it only covers what this package adds.

| Feature | What it adds | Settings | `ExtendedTM1Service` | `ConcurrentTM1Service` |
|---|---|---|:-:|:-:|
| 1. [Config file](#1-config-file) | Read any `TM1Service` argument from an ini file section | `config_file`, `config_section` | ✓ | ✓ |
| 2. [PAW sign-in](#2-paw-sign-in) | Browser sign-in through Planning Analytics Workspace, with the token refreshed mid-session | `use_paw_oauth`, `paw_client_id`, `paw_client_secret`, `paw_redirect_uri` | ✓ | ✓ |
| 3. [Verbose TM1 errors](#3-verbose-tm1-errors) | Process error logs added to failed TI-backed writes | `verbose_errors`, `error_log_limit` | ✓ | ✓ |
| 4. [Concurrent calls](#4-concurrent-calls) | Each call runs on a thread as soon as its inputs are ready | `max_workers` | | ✓ |

## Install

Needs Python 3.12+ and TM1py 2.5.0+.

```bash
pip install "tm1py-extended[keyring]"
```

Optional extras:

- `[keyring]`: keep the PAW refresh token in the OS credential store, so later runs sign in without a browser.
- `[test]`: pytest, and pandas for the stub tests.

To pin a release, use e.g. `tm1py-extended==0.1.0`. Until 1.0, a minor version bump (0.1 to 0.2) may include breaking changes; the [release notes](https://github.com/bdunleavy22/tm1py-extended/releases) list them.

## The two classes

- **`ExtendedTM1Service`** is a drop-in `TM1Service`. It takes every `TM1Service` argument, plus the settings in the table above.
- **`ConcurrentTM1Service`** takes the same arguments plus `max_workers`. Its calls return `Task`s instead of values; see [Concurrent calls](#4-concurrent-calls).

```python
from tm1py_extended import ExtendedTM1Service

with ExtendedTM1Service(address="tm1.example.com", port=12354, ssl=True, user="admin", password="...") as tm1:
    print(tm1.server.get_server_name())
```

## Features

### 1. Config file

Pass `config_file` and `config_section`, and the section's keys are used as arguments:

```ini
[my_server]
address = tm1.example.com
port = 12354
ssl = true
user = admin
password = <password>
```

```python
with ExtendedTM1Service(config_file="config.ini", config_section="my_server") as tm1:
    ...
```

- A section takes any `TM1Service` argument and any setting from this package.
- Values from the file override keyword arguments with the same name.
- `config_file` without an extension gets `.ini`; a relative path is resolved against the current directory.
- True/false settings accept `true`/`false`, `yes`/`no`, `on`/`off` or `1`/`0`.
- Put comments on their own line: `configparser` keeps a trailing `; comment` as part of the value.

### 2. PAW sign-in

Signs in through Planning Analytics Workspace in the browser (OAuth with PKCE) and keeps the access token refreshed, so long sessions don't expire. Point `base_url` at PAW's API route and turn on `use_paw_oauth`:

```ini
[my_paw_server]
base_url = https://<paw-host>/api/v1/tm1/<database>
use_paw_oauth = keyring
paw_client_id = <PAW OAuth client ID>
paw_client_secret = <PAW OAuth client secret>
```

| Setting | Meaning |
|---|---|
| `base_url` | PAW's API route, not TM1's own REST endpoint. TM1 11 on IBM Cloud: `https://<host>/api/v1/tm1/<database>`. TM1 12 Planning Analytics as a Service: `https://<host>/api/<tenant>/v0/tm1/<database>`. |
| `use_paw_oauth` | `true` or `in_memory`: keep the refresh token for this process only. `keyring`: keep it in the OS credential store (needs the `[keyring]` extra), so later runs sign in without a browser until it expires. |
| `paw_client_id` | The PAW OAuth client's ID. Not TM1 12's `application_client_id`. |
| `paw_client_secret` | **Required for TM1 12.** Without it the first sign-in works, but every token refresh fails with `invalid_client: cannot retrieve client credentials`, so the session breaks when its first token expires. If your PAW client has no secret, register a confidential client. TM1 11 on IBM Cloud works without it. |
| `paw_redirect_uri` | Defaults to `http://127.0.0.1:8000/oauth/paw/callback`, which must be registered on the PAW client. It must use `127.0.0.1` or `[::1]` with an explicit port, not `localhost`. |

The first sign-in opens a browser tab, which closes itself afterwards if the browser allows it. `use_paw_oauth` can't be combined with `access_token`.

To sign in without a TM1 service, e.g. to call PAW's own API, use `PawOAuthSession` directly; its module docstring has an example.

### 3. Verbose TM1 errors

When a write that runs a TI process fails (e.g. `use_blob=True` or `use_ti=True`), TM1py's exception only names the error log files. With `verbose_errors`, their contents are added to the exception message:

- **`ExtendedTM1Service`** adds them when the error leaves the `with` block.
- **`ConcurrentTM1Service`** adds them when the write Task fails, so they're there however the error reaches you.

`error_log_limit` caps the lines taken from each log; omit it for all.

```python
from TM1py.Exceptions import TM1pyWriteFailureException, TM1pyWritePartialFailureException

from tm1py_extended import ExtendedTM1Service

try:
    with ExtendedTM1Service(config_file="config.ini", config_section="my_server",
                            verbose_errors=True, error_log_limit=20) as tm1:
        tm1.cells.write("Sales", {("2026", "Jan", "Revenue"): 100}, use_blob=True)
except (TM1pyWriteFailureException, TM1pyWritePartialFailureException) as error:
    print(error.message)  # TM1py's message, then each error log's file name and contents
```

### 4. Concurrent calls

`ConcurrentTM1Service` returns a `Task` from every service call straight away, and starts the call on a thread once any Tasks passed into it have finished. `max_workers` (default 30) caps concurrent calls and also sets the connection pool size.

It connects when created. Use it in a `with` block, or keep it open and share it across functions, then call `tm1.close()` when you're done. Like `TM1Service`, an unclosed service never logs out: its session and idle threads last until the object is garbage-collected. It can't be shared across processes; pass TM1py's `session_id` to a new service in each process instead.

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
- `with tm1.group():` waits, when the block ends, for the calls started inside it (including from functions it calls), and raises their errors not yet retrieved. Calls started elsewhere don't hold it up.
- `tm1.after([write], tm1.processes.execute_with_return, "report")` starts a call only once `write` has finished, for steps that don't take each other's results.
- `tm1.sync` doesn't wait for running Tasks: call `.result()` on a background write before a sync read that depends on it.

A Task can't be used as a plain value: `if task`, `for x in task` and `task == value` raise `TypeError`. Call `.result()` first.

**Errors.** A call whose input Task failed doesn't run; it fails with the same error. Leaving the `with` block, or `close()`, waits for every call, then raises an `ExceptionGroup` of the errors nobody retrieved with `result()`, `gather()` or a `group()`. If you never close the service and never retrieve an error, nobody sees it. Errors you've already retrieved aren't raised again. A failed Task's traceback starts at the line that created it.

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

**Types.** Type checkers and IDEs see each call's return type as a `Task` of TM1py's type. `Task` is exported for your own annotations, e.g. `def total(cube: Task[Cube]) -> ...`.

## Development

```bash
pip install -e ".[keyring,test]"
pytest            # offline tests, no server needed
pytest -m live    # read-only tests against every section in config.ini
```

Live tests sign in once per `config.ini` section for the shared service; `in_memory` sections sign in once more for the concurrent test. `config.ini` holds secrets and is excluded from git.

The types for `ConcurrentTM1Service` come from `tm1py_extended/_services.pyi`, generated from the installed TM1py. After upgrading TM1py, regenerate it on Python 3.14 with `python -m tm1py_extended.generate_stub`; `test_stub_is_up_to_date` fails until you do. Older Pythons write unions differently, so the test only runs on 3.14.
