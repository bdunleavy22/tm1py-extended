"""Tests that need no TM1 server or PAW sign-in."""

import base64
import hashlib
import subprocess
import sys
import threading
from unittest import mock

import pytest
import requests
from TM1py.Exceptions import TM1pyWriteFailureException

import tm1py_extended.errors as errors
import tm1py_extended.tm1_service as tm1_service
from tm1py_extended import oauth
from tm1py_extended.oauth import InMemoryTokenCache, KeyringTokenCache, OAuthError, PawOAuthSession
from tm1py_extended.rest_service import ExtendedRestService
from tm1py_extended.utils.config import as_bool, read_config_file_section

BASE_V11 = "https://eu.planning-analytics.cloud.ibm.com/api/v1/tm1/Sales"
BASE_V12 = "https://us-east-1.planninganalytics.saas.ibm.com/api/ABC123/v0/tm1/Sales"


def make_session(**kwargs):
    return PawOAuthSession.from_base_url(BASE_V11, client_id="client", **kwargs)


def token_response(status=200, body=None):
    response = mock.Mock(spec=requests.Response)
    response.status_code = status
    response.ok = status < 400
    response.json.return_value = body if body is not None else {}
    response.text = str(body)
    return response


class FakeKeyring:
    """In-memory stand-in for the keyring module."""

    class errors:
        class PasswordDeleteError(Exception):
            pass

    def __init__(self):
        self.store = {}

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        self.store[(service, name)] = value

    def delete_password(self, service, name):
        if (service, name) not in self.store:
            raise self.errors.PasswordDeleteError()
        del self.store[(service, name)]


@pytest.fixture
def fake_keyring():
    fake = FakeKeyring()
    with mock.patch.dict(sys.modules, {"keyring": fake, "keyring.errors": fake.errors}):
        yield fake


# -- packaging ----------------------------------------------------------------------


def test_package_imports_outside_project_folder(tmp_path):
    code = "import tm1py_extended as p; print(p.ExtendedTM1Service, p.PawOAuthSession)"
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# -- KeyringTokenCache ----------------------------------------------------------------


def test_keyring_cache_without_keyring_gives_install_hint():
    with mock.patch.dict(sys.modules, {"keyring": None, "keyring.errors": None}):
        with pytest.raises(ImportError, match=r"tm1py-extended\[keyring\]"):
            KeyringTokenCache("key")


def test_keyring_cache_round_trips_long_token_in_chunks(fake_keyring):
    cache = KeyringTokenCache("key")
    token = "x" * (KeyringTokenCache.CHUNK_SIZE * 2 + 5)
    cache.save_refresh_token(token)
    assert cache.load_refresh_token() == token
    assert all(len(v) <= KeyringTokenCache.CHUNK_SIZE for v in fake_keyring.store.values())


def test_keyring_cache_missing_chunk_reads_as_no_token(fake_keyring):
    cache = KeyringTokenCache("key")
    cache.save_refresh_token("y" * (KeyringTokenCache.CHUNK_SIZE + 1))
    del fake_keyring.store[(KeyringTokenCache.DEFAULT_SERVICE, "key#1")]
    assert cache.load_refresh_token() is None


def test_keyring_cache_save_none_clears_all_entries(fake_keyring):
    cache = KeyringTokenCache("key")
    cache.save_refresh_token("z" * (KeyringTokenCache.CHUNK_SIZE + 1))
    cache.save_refresh_token(None)
    assert fake_keyring.store == {}
    assert cache.load_refresh_token() is None


def test_keyring_cache_uses_package_service_name(fake_keyring):
    KeyringTokenCache("key").save_refresh_token("token")
    assert {service for service, _ in fake_keyring.store} == {"tm1py_extended"}


# -- PawOAuthSession.from_base_url --------------------------------------------------


@pytest.mark.parametrize(
    "base_url, origin",
    [
        (BASE_V11, "https://eu.planning-analytics.cloud.ibm.com"),
        (BASE_V12, "https://us-east-1.planninganalytics.saas.ibm.com"),
    ],
)
def test_from_base_url_derives_endpoints(base_url, origin):
    session = PawOAuthSession.from_base_url(base_url, client_id="client")
    assert session._auth_url == f"{origin}/oauth2/authorize"
    assert session._token_url == f"{origin}/oauth2/token"


def test_from_base_url_rejects_cam_only_route_and_suggests_paw_route():
    with pytest.raises(ValueError, match=r"/api/v1/tm1/Sales"):
        PawOAuthSession.from_base_url("https://eu.planning-analytics.cloud.ibm.com/tm1/api/Sales", client_id="c")


@pytest.mark.parametrize("base_url", ["", "eu.planning-analytics.cloud.ibm.com/api/v1/tm1/Sales"])
def test_from_base_url_rejects_url_without_scheme_or_host(base_url):
    with pytest.raises(ValueError):
        PawOAuthSession.from_base_url(base_url, client_id="client")


# -- PawOAuthSession tokens ---------------------------------------------------------


def test_access_token_returns_cached_token_while_valid():
    session = make_session()
    session._store({"access_token": "a1", "expires_in": 3600})
    with mock.patch.object(oauth.requests, "post") as post:
        assert session.access_token() == "a1"
    post.assert_not_called()


def test_access_token_refreshes_near_expiry():
    session = make_session()
    session._store({"access_token": "old", "refresh_token": "r1", "expires_in": oauth.EXPIRY_SKEW_SECONDS - 1})
    reply = token_response(body={"access_token": "new", "refresh_token": "r2", "expires_in": 3600})
    with mock.patch.object(oauth.requests, "post", return_value=reply) as post:
        assert session.access_token() == "new"
    assert post.call_args.kwargs["data"]["refresh_token"] == "r1"
    assert session._cache.load_refresh_token() == "r2"


def test_access_token_without_refresh_token_raises():
    with pytest.raises(OAuthError, match="login"):
        make_session().access_token()


def test_login_refreshes_silently_from_cached_token():
    cache = InMemoryTokenCache()
    cache.save_refresh_token("r1")
    session = make_session(cache=cache)
    reply = token_response(body={"access_token": "a1", "refresh_token": "r2"})
    with mock.patch.object(oauth.requests, "post", return_value=reply), mock.patch.object(
        session, "_authorize"
    ) as authorize:
        session.login()
    authorize.assert_not_called()
    assert session.access_token() == "a1"
    assert cache.load_refresh_token() == "r2"


def test_login_falls_back_to_browser_when_refresh_fails():
    cache = InMemoryTokenCache()
    cache.save_refresh_token("stale")
    session = make_session(cache=cache)
    replies = [token_response(400, {"error": "invalid_grant"}), token_response(body={"access_token": "a1"})]
    with mock.patch.object(oauth.requests, "post", side_effect=replies) as post, mock.patch.object(
        session, "_authorize", return_value=("code", "verifier")
    ) as authorize:
        session.login()
    authorize.assert_called_once()
    assert post.call_args.kwargs["data"]["grant_type"] == "authorization_code"
    assert post.call_args.kwargs["data"]["code_verifier"] == "verifier"
    assert session.access_token() == "a1"


def test_public_client_sends_client_id_in_body():
    reply = token_response(body={"access_token": "a1"})
    with mock.patch.object(oauth.requests, "post", return_value=reply) as post:
        make_session()._token_request({"grant_type": "refresh_token"})
    assert post.call_args.kwargs["auth"] is None
    assert post.call_args.kwargs["data"]["client_id"] == "client"


def test_confidential_client_uses_basic_auth():
    reply = token_response(body={"access_token": "a1"})
    with mock.patch.object(oauth.requests, "post", return_value=reply) as post:
        make_session(client_secret="secret")._token_request({"grant_type": "refresh_token"})
    assert post.call_args.kwargs["auth"] == ("client", "secret")
    assert "client_id" not in post.call_args.kwargs["data"]


@pytest.mark.parametrize(
    "reply",
    [token_response(401, {"error": "invalid_client"}), token_response(200, {"token_type": "bearer"})],
    ids=["http-error", "no-access-token"],
)
def test_token_request_failures_raise_oauth_error(reply):
    with mock.patch.object(oauth.requests, "post", return_value=reply):
        with pytest.raises(OAuthError):
            make_session()._token_request({"grant_type": "refresh_token"})


def test_token_request_network_error_raises_oauth_error():
    with mock.patch.object(oauth.requests, "post", side_effect=requests.ConnectionError("down")):
        with pytest.raises(OAuthError):
            make_session()._token_request({"grant_type": "refresh_token"})


# -- PawOAuthSession sign-in security -----------------------------------------------


def test_pkce_challenge_is_s256_of_verifier():
    verifier, challenge = PawOAuthSession._make_verifier_and_challenge()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected


def test_redirect_with_wrong_state_is_rejected():
    session = make_session()
    server = mock.Mock()
    with mock.patch.object(session, "_open_listener", return_value=server), mock.patch.object(
        session, "_wait_for_redirect", return_value={"code": ["c"], "state": ["not-the-state"]}
    ), mock.patch.object(oauth.webbrowser, "open"):
        with pytest.raises(OAuthError, match="State"):
            session._authorize(open_browser=True, listener_timeout=1)
    server.server_close.assert_called_once()


def test_redirect_listener_captures_code_and_tries_to_close_tab():
    server = oauth._RedirectServer("127.0.0.1", 0, "/cb")
    port = server.server_address[1]
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    try:
        page = requests.get(f"http://127.0.0.1:{port}/cb?code=abc&state=s", timeout=5).text
    finally:
        thread.join(timeout=5)
        server.server_close()
    assert server.captured == {"code": ["abc"], "state": ["s"]}
    assert "window.close()" in page
    assert "You can close this tab" in page


@pytest.mark.parametrize("redirect_uri", ["http://localhost:8000/cb", "https://127.0.0.1:8000/cb", "http://127.0.0.1/cb"])
def test_redirect_uri_must_be_http_loopback_with_port(redirect_uri):
    with pytest.raises(ValueError):
        make_session(redirect_uri=redirect_uri)


# -- ExtendedRestService use_paw_oauth ---------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        (False, None),
        ("false", None),
        ("", None),
        (True, "in_memory"),
        ("True", "in_memory"),
        ("in_memory", "in_memory"),
        ("keyring", "keyring"),
    ],
)
def test_use_paw_oauth_maps_to_cache(value, expected):
    assert ExtendedRestService._paw_oauth_cache(value) == expected


def test_use_paw_oauth_passes_cache_object_through():
    cache = InMemoryTokenCache()
    assert ExtendedRestService._paw_oauth_cache(cache) is cache


def test_use_paw_oauth_rejects_unknown_value():
    with pytest.raises(ValueError):
        ExtendedRestService._paw_oauth_cache("sometimes")


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"base_url": BASE_V11, "paw_client_id": "c", "access_token": "t"}, "cannot be combined"),
        ({"paw_client_id": "c"}, "base_url"),
        ({"base_url": BASE_V11}, "paw_client_id"),
    ],
)
def test_use_paw_oauth_setup_errors_before_connecting(kwargs, message):
    with mock.patch("TM1py.RestService.__init__") as connect:
        with pytest.raises(ValueError, match=message):
            ExtendedRestService(use_paw_oauth=True, **kwargs)
    connect.assert_not_called()


# -- config ---------------------------------------------------------------------------


def test_read_config_adds_ini_suffix_and_picks_section(tmp_path):
    (tmp_path / "servers.ini").write_text("[one]\nbase_url = a\n[two]\nbase_url = b\n")
    section = read_config_file_section(str(tmp_path / "servers"), "two")
    assert section["base_url"] == "b"


# -- verbose_errors -------------------------------------------------------------------


def offline_service(**settings):
    """ExtendedTM1Service whose REST layer is a mock holding ``settings`` as its resolved kwargs."""
    rest = mock.Mock(_kwargs=settings, version="11.8.0")
    with mock.patch.object(tm1_service, "ExtendedRestService", return_value=rest):
        service = tm1_service.ExtendedTM1Service(**settings)
    service.logout = mock.Mock()
    return service


def test_write_failure_message_includes_trimmed_error_logs():
    error = TM1pyWriteFailureException(statuses=["Aborted"], error_log_files=["TM1ProcessError_1.log"])
    with mock.patch.object(errors, "read_process_error_log", return_value="line 1\nline 2\nline 3"):
        with pytest.raises(TM1pyWriteFailureException) as raised:
            with offline_service(verbose_errors=True, error_log_limit=2):
                raise error
    assert "TM1ProcessError_1.log" in raised.value.message
    assert "line 2" in raised.value.message
    assert "line 3" not in raised.value.message


def test_write_failure_message_notes_unreadable_log():
    error = TM1pyWriteFailureException(statuses=["Aborted"], error_log_files=["missing.log"])
    with mock.patch.object(errors, "read_process_error_log", side_effect=RuntimeError("gone")):
        with pytest.raises(TM1pyWriteFailureException) as raised:
            with offline_service(verbose_errors=True):
                raise error
    assert "could not read missing.log: gone" in raised.value.message


def test_write_failure_message_unchanged_by_default():
    error = TM1pyWriteFailureException(statuses=["Aborted"], error_log_files=["TM1ProcessError_1.log"])
    original = error.message
    with mock.patch.object(errors, "read_process_error_log") as read_log:
        with pytest.raises(TM1pyWriteFailureException):
            with offline_service():
                raise error
    read_log.assert_not_called()
    assert error.message == original


def test_verbose_errors_read_from_config_strings():
    service = offline_service(verbose_errors="true", error_log_limit="5")
    assert service._verbose_errors is True
    assert service._error_log_limit == 5


@pytest.mark.parametrize("value, expected", [(None, False), ("", False), ("False", False), ("yes", True), (True, True)])
def test_as_bool(value, expected):
    assert as_bool(value) is expected


def test_as_bool_rejects_unknown_text():
    with pytest.raises(ValueError, match="verbose_errors"):
        as_bool("sometimes", "verbose_errors")
