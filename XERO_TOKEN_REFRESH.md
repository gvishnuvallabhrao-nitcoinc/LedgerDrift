# Refreshing an expired Xero token

`XERO_ACCESS_TOKEN` expires every 30 minutes. When "Sync from Xero" or
"Discover Xero contacts" starts failing with a 502 mentioning an expired
token, do this.

## Fast path (routine — use this first)

One command, no browser needed:

```bash
bash backend/scripts/refresh_xero_token.sh
docker compose up -d --force-recreate backend worker
```

The script reads `XERO_CLIENT_ID` / `XERO_CLIENT_SECRET` / `XERO_REFRESH_TOKEN`
from `.env`, calls Xero's refresh-token grant, and rewrites `.env` in place
with the new `XERO_ACCESS_TOKEN` **and** a newly-rotated `XERO_REFRESH_TOKEN`
(Xero invalidates the old refresh token on every use, so the script must
save the new one or the *next* refresh will fail with "Refresh token has
been consumed"). `docker compose restart` does **not** reread `.env` — the
`--force-recreate` step above is required.

This works for up to 60 days from the last time a refresh token was issued.

## Fallback (rare — only if the command above fails)

If you see `"Refresh token has been consumed"` or `"invalid_grant"`, the
stored refresh token is dead (used elsewhere, or older than 60 days) and
there's no way around redoing the browser authorization once. Full manual
steps, redirect URI setup, and troubleshooting notes are in
[README.md's "Xero connector" section](README.md#xero-connector-phase-5) —
follow that from step 3 onward (steps 1–2, creating the Xero app itself,
only need doing once). Short version:

1. Open this URL in a browser already logged into Xero (fill in your
   `XERO_CLIENT_ID` from `.env`):
   ```
   https://login.xero.com/identity/connect/authorize?response_type=code&client_id=YOUR_CLIENT_ID&redirect_uri=https://oauth.pstmn.io/v1/callback&scope=openid%20profile%20email%20accounting.invoices.read%20offline_access&state=refresh1
   ```
2. After consenting, read the `code=` value out of the resulting page's
   **address bar** (the page itself may render blank — that's expected).
3. Exchange it immediately (codes expire in seconds/minutes and are
   single-use):
   ```bash
   curl -s -X POST "https://identity.xero.com/connect/token" \
     -d "grant_type=authorization_code" \
     -d "code=THE_CODE" \
     -d "redirect_uri=https://oauth.pstmn.io/v1/callback" \
     -d "client_id=YOUR_CLIENT_ID" \
     -d "client_secret=YOUR_CLIENT_SECRET"
   ```
4. Put the response's `access_token` into `XERO_ACCESS_TOKEN` and
   `refresh_token` into `XERO_REFRESH_TOKEN` in `.env`, then
   `docker compose up -d --force-recreate backend worker`. From here on,
   the fast path above works again for another 60 days.
