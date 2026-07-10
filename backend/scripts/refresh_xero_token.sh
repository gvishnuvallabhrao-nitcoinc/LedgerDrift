#!/usr/bin/env bash
# Refreshes the Xero access token using the stored refresh token and rewrites
# .env in place with the new access_token + rotated refresh_token.
#
# Xero invalidates XERO_REFRESH_TOKEN on every use (single-use, rotating), so
# this script must save the new one it gets back or the *next* refresh will
# fail with "Refresh token has been consumed" — bit us live before this
# script existed. XERO_CLIENT_ID/XERO_CLIENT_SECRET/XERO_REFRESH_TOKEN are
# only populated in .env after the first manual OAuth exchange (see README's
# Xero connector section) — this script can't bootstrap that first pair.
#
# Runs on the host, not inside the backend container: .env lives at the repo
# root and is passed to containers via docker-compose's `env_file:`, not
# bind-mounted, so a script running inside the container has no path back to
# it to write updates.
#
# Usage (from anywhere, requires curl):
#   bash backend/scripts/refresh_xero_token.sh
#
# `docker compose restart` does NOT reread .env — after this succeeds, run:
#   docker compose up -d --force-recreate backend worker
set -euo pipefail

ENV_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/.env"

client_id=$(sed -n 's/^XERO_CLIENT_ID=//p' "$ENV_FILE")
client_secret=$(sed -n 's/^XERO_CLIENT_SECRET=//p' "$ENV_FILE")
refresh_token=$(sed -n 's/^XERO_REFRESH_TOKEN=//p' "$ENV_FILE")

if [[ -z "$client_id" || -z "$client_secret" || -z "$refresh_token" ]]; then
  echo "Missing XERO_CLIENT_ID / XERO_CLIENT_SECRET / XERO_REFRESH_TOKEN in $ENV_FILE." >&2
  echo "These are only populated after the first manual OAuth exchange — see README's Xero connector section." >&2
  exit 1
fi

response=$(curl -sf -X POST "https://identity.xero.com/connect/token" \
  -d "grant_type=refresh_token" \
  -d "refresh_token=${refresh_token}" \
  -d "client_id=${client_id}" \
  -d "client_secret=${client_secret}")

access_token=$(printf '%s' "$response" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
new_refresh_token=$(printf '%s' "$response" | sed -n 's/.*"refresh_token":"\([^"]*\)".*/\1/p')

if [[ -z "$access_token" || -z "$new_refresh_token" ]]; then
  echo "Refresh failed: $response" >&2
  exit 1
fi

# & and \ are special in sed's replacement text; tokens are base64url in
# practice (never contain either) but escape defensively anyway.
esc_access_token=$(printf '%s' "$access_token" | sed -e 's/[&\\]/\\&/g')
esc_refresh_token=$(printf '%s' "$new_refresh_token" | sed -e 's/[&\\]/\\&/g')

sed -i \
  -e "s|^XERO_ACCESS_TOKEN=.*|XERO_ACCESS_TOKEN=${esc_access_token}|" \
  -e "s|^XERO_REFRESH_TOKEN=.*|XERO_REFRESH_TOKEN=${esc_refresh_token}|" \
  "$ENV_FILE"

echo "Refreshed — new access token is valid for 30 minutes."
echo "Now run: docker compose up -d --force-recreate backend worker"
