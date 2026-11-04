"""Tests against each server in config.ini. Run with: pytest -m live"""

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
