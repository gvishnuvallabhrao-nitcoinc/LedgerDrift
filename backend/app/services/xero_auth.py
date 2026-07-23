"""Xero OAuth2 token lifecycle — keeps a valid access token available without
the manual host-side refresh dance (backend/scripts/refresh_xero_token.sh).

Xero access tokens live only 30 minutes, and the refresh token rotates on
every use (single-use). This module persists the rotating pair in the DB
(app/models/xero_token.py) — the container can't write .env back — and:

  - refreshes proactively when the cached access token is at/near expiry
    (the normal path — no wasted failed call), and
  - is retried reactively by the routes on a 401 (belt-and-suspenders for
    clock skew or a token invalidated early upstream).

The .env XERO_REFRESH_TOKEN is only a bootstrap seed for a fresh database;
once a row exists, the DB is the source of truth. client_id/client_secret
never rotate and stay in settings.

A dead refresh token (used elsewhere, or >60 days old) is unrecoverable here
by design — it needs the one-time browser re-auth from XERO_TOKEN_REFRESH.md.
That surfaces as XeroAuthError, which the routes turn into a 502 with an
actionable message, never a 401 (a 401 would log the user out of LedgerDrift
itself — see the sync route's docstring).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.xero_token import XeroToken

XERO_TOKEN_URL = "https://identity.xero.com/connect/token"

# Refresh this many seconds before the token's stated expiry, so a token
# that's about to lapse mid-request is renewed first rather than 401ing.
EXPIRY_MARGIN_SECONDS = 120


class XeroAuthError(Exception):
    """Refresh failed unrecoverably (consumed/invalid refresh token). The
    stored token is dead and only the manual browser re-auth can fix it."""


def _get_row(db: Session) -> XeroToken | None:
    return db.query(XeroToken).first()


def refresh_access_token(refresh_token: str, *, transport: httpx.BaseTransport | None = None) -> dict:
    """Pure HTTP: exchange a refresh token for a new token set. No DB. Returns
    the parsed Xero response ({access_token, refresh_token, expires_in, ...}).
    Raises XeroAuthError on a dead/invalid refresh token, and lets other
    httpx errors (network, 5xx) propagate for the caller to map to a 502."""
    settings = get_settings()
    if not refresh_token:
        raise XeroAuthError(
            "No Xero refresh token available — set XERO_REFRESH_TOKEN from the "
            "one-time manual OAuth exchange (see README's Xero connector section)."
        )
    with httpx.Client(timeout=30.0, transport=transport) as client:
        response = client.post(
            XERO_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": settings.xero_client_id,
                "client_secret": settings.xero_client_secret,
            },
        )
    if response.status_code == 400:
        # invalid_grant / "Refresh token has been consumed" — dead token.
        raise XeroAuthError(
            "Xero refresh token is dead (consumed or expired) — the one-time "
            "browser re-authorization is required (see XERO_TOKEN_REFRESH.md)."
        )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("access_token") or not payload.get("refresh_token"):
        raise XeroAuthError(f"Xero refresh returned no tokens: {payload}")
    return payload


def _persist(db: Session, payload: dict) -> str:
    expires_in = int(payload.get("expires_in", 1800))
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    row = _get_row(db)
    if row is None:
        row = XeroToken()
        db.add(row)
    row.access_token = payload["access_token"]
    row.refresh_token = payload["refresh_token"]
    row.expires_at = expires_at
    db.commit()
    return row.access_token


def force_refresh(db: Session, *, transport: httpx.BaseTransport | None = None) -> str:
    """Refresh unconditionally, persist the rotated pair, return the new access
    token.

    Prefers the live DB refresh token; falls back to the .env seed. The
    fallback is the recovery path: if the DB token is dead (>60 days, or used
    elsewhere) the operator does the one-time browser re-auth and pastes the
    fresh token into .env — a *different* seed is then tried after the dead DB
    token fails, so recovery needs no manual DB surgery. When the DB token is
    still good it's used first and the seed is never touched (no needless
    rotation)."""
    row = _get_row(db)
    db_token = row.refresh_token if row and row.refresh_token else ""
    seed = get_settings().xero_refresh_token

    candidates = [t for t in (db_token, seed) if t]
    # De-dupe while preserving order (DB token first) — no point trying the
    # same value twice when DB and .env still agree.
    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        raise XeroAuthError(
            "No Xero refresh token available — set XERO_REFRESH_TOKEN from the "
            "one-time manual OAuth exchange (see README's Xero connector section)."
        )

    last_error: XeroAuthError | None = None
    for refresh_token in candidates:
        try:
            return _persist(db, refresh_access_token(refresh_token, transport=transport))
        except XeroAuthError as exc:
            last_error = exc
    raise last_error  # every candidate was dead — genuinely needs re-auth


def get_valid_access_token(db: Session, *, transport: httpx.BaseTransport | None = None) -> str:
    """Return a currently-valid access token, refreshing (and persisting) only
    if the cached one is missing or within EXPIRY_MARGIN_SECONDS of expiry."""
    row = _get_row(db)
    if row and row.access_token:
        margin = timedelta(seconds=EXPIRY_MARGIN_SECONDS)
        if row.expires_at and row.expires_at - margin > datetime.now(timezone.utc):
            return row.access_token
    return force_refresh(db, transport=transport)
