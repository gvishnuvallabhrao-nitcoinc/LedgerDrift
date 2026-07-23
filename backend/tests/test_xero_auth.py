"""Hermetic tests for the Xero token-refresh HTTP logic (app/services/
xero_auth.refresh_access_token), using httpx.MockTransport so they run with
no live Xero account — same approach as test_xero_connector. The DB-backed
persistence/orchestration (get_valid_access_token / force_refresh) is verified
live against Postgres, not here."""
import httpx
import pytest

from app.services import xero_auth
from app.services.xero_auth import XeroAuthError, refresh_access_token


def _transport(handler):
    return httpx.MockTransport(handler)


def test_refresh_returns_new_token_set_on_success():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 1800},
        )

    payload = refresh_access_token("old-refresh", transport=_transport(handler))

    assert payload["access_token"] == "new-access"
    assert payload["refresh_token"] == "new-refresh"
    # Sends the refresh grant to Xero's identity token endpoint.
    assert str(captured[0].url) == xero_auth.XERO_TOKEN_URL
    assert b"grant_type=refresh_token" in captured[0].content
    assert b"old-refresh" in captured[0].content


def test_refresh_raises_xero_auth_error_on_dead_token():
    """A consumed/expired refresh token comes back as HTTP 400 invalid_grant —
    unrecoverable without the manual browser re-auth, so it must surface as the
    typed XeroAuthError the routes turn into an actionable 502, not a generic
    error."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(XeroAuthError):
        refresh_access_token("consumed-token", transport=_transport(handler))


def test_refresh_raises_when_no_refresh_token_available():
    with pytest.raises(XeroAuthError):
        refresh_access_token("", transport=_transport(lambda r: httpx.Response(200, json={})))


def test_refresh_raises_when_response_missing_tokens():
    def handler(request: httpx.Request) -> httpx.Response:
        # 200 but no tokens — treat as a failure, don't persist a blank token.
        return httpx.Response(200, json={"expires_in": 1800})

    with pytest.raises(XeroAuthError):
        refresh_access_token("some-token", transport=_transport(handler))
