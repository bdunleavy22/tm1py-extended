# tm1py-ext

`ExtendedTM1Service` is a drop-in TM1py `TM1Service` that adds:

- settings from a `config.ini` section,
- sign-in through Planning Analytics Workspace (PAW) in the browser (OAuth with PKCE), with the access token refreshed mid-session,
- process error logs added to TI-backed write failures (`verbose_errors`).

## Install

Needs Python 3.10+. TM1py is pinned to [tm1py PR 1498](https://github.com/cubewise-code/tm1py/pull/1498) until it is released, so `git` must be available.

If you have access to this repo, install with:

```bash
pip install "tm1py-ext[keyring] @ git+https://github.com/cubewise-na/paw-tm1-service"
```

Or from a local copy:

```bash
pip install path/to/tm1py-ext
```

Optional extras:

- `[keyring]`: keep the refresh token in the OS credential store, so later runs sign in without a browser.
- `[test]`: pytest, for running the tests.

```bash
pip install -e ".[keyring,test]"
```

## Setup

Add one section per server to `config.ini`:

```ini
[my_server]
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

`config.ini` holds secrets and is excluded from git.

## Use

With a `config.ini` section:

```python
from tm1py_ext import ExtendedTM1Service

with ExtendedTM1Service(config_file="config.ini", config_section="my_server") as tm1:
    print(tm1.server.get_server_name())
```

Or pass the same settings as keyword arguments:

```python
from tm1py_ext import ExtendedTM1Service

with ExtendedTM1Service(
    base_url="https://<paw-host>/api/v1/tm1/<database>",
    use_paw_oauth="keyring",  # or True for this process only
    paw_client_id="<PAW OAuth client ID>",
    paw_client_secret="<PAW OAuth client secret>",
) as tm1:
    print(tm1.server.get_server_name())
```

Any other `TM1Service` argument (e.g. `timeout`, `session_context`) can be passed the same way. When `config_file` is given, its values override keyword arguments with the same name.

The first sign-in opens a browser tab, which closes itself afterwards if the browser allows it.

### Verbose TM1 errors

Set `verbose_errors=True` (or `verbose_errors = true` in `config.ini`). When a write that runs a TI process fails (e.g. `use_blob=True` or `use_ti=True`) and the error leaves the `with` block, the process error logs are added to the exception message:

```python
from TM1py.Exceptions import TM1pyWriteFailureException, TM1pyWritePartialFailureException

from tm1py_ext import ExtendedTM1Service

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

## Tests

```bash
pytest
```

runs the offline tests (no server needed).

```bash
pytest -m live
```

runs read-only tests once for every section in `config.ini`, with one browser sign-in per section.
