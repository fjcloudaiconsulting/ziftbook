#!/usr/bin/env bash
# Post-deploy smoke (INFRA-120), same interface as TBD's smoke script. Run by cloud-infra's
# post-deploy smoke against the live URL at the deployed tag: it copies this file out of the backend
# image (/app/scripts/smoke-test.sh, INFRA-303) and runs it with bash from another directory, so it
# may use only bash, curl and python3 and must read nothing relative to itself.
# Read-only: two GETs, no writes.
#
#   1. GET /api/healthz             liveness, no dependencies
#   2. GET /api/health/dependencies 200 only when the database answers SELECT 1
#
# Env: SMOKE_BASE_URL (required, e.g. https://dev.ziftbook.com). SMOKE_USERNAME / SMOKE_PASSWORD are
# ignored (interface parity with TBD): there is no login check yet.
# Exit: 0 all passed, 1 a check failed, 2 SMOKE_BASE_URL missing.
set -uo pipefail

BASE_URL="${SMOKE_BASE_URL:-}"
[[ -n "$BASE_URL" ]] || { echo "SMOKE_BASE_URL is not set"; exit 2; }
BASE_URL="${BASE_URL%/}"
failed=0

check() { # <path>: expects 200
  local body status
  body="$(mktemp)"
  status="$(curl --silent --show-error --max-time 15 --connect-timeout 5 -o "$body" -w '%{http_code}' \
    "$BASE_URL$1")" || status=000
  if [[ "$status" == 200 ]]; then echo "ok   GET $1 (200)"
  else echo "FAIL GET $1: expected 200, got $status; body: $(head -c 200 "$body" | tr -d '\n')"; failed=1; fi
  rm -f "$body"
}

echo "Smoke testing $BASE_URL"
check /api/healthz
check /api/health/dependencies
(( failed == 0 )) && { echo "All smoke checks passed."; exit 0; }
echo "Smoke checks FAILED."
exit 1
