#!/usr/bin/env bash
set -euo pipefail

portal_url="${1:-https://flexschools.ng}"
admin_url="${2:-https://admin.flexschools.ng}"
api_url="${3:-https://api.flexschools.ng}"

for url in "${portal_url}" "${admin_url}" "${api_url}"; do
  if [[ "${url}" != https://* ]]; then
    echo "Smoke-test URLs must use HTTPS: ${url}" >&2
    exit 64
  fi
done

work_dir="$(mktemp -d)"
trap 'rm -rf -- "${work_dir}"' EXIT
request_id="smoke-$(date -u +%Y%m%dT%H%M%SZ)-$$"

fetch() {
  local name="$1"
  local url="$2"
  local expected_status="$3"
  local status

  status="$(
    curl \
      --silent \
      --show-error \
      --location \
      --connect-timeout 5 \
      --max-time 20 \
      --header "X-Request-ID: ${request_id}" \
      --dump-header "${work_dir}/${name}.headers" \
      --output "${work_dir}/${name}.body" \
      --write-out '%{http_code}' \
      "${url}"
  )"

  if [[ "${status}" != "${expected_status}" ]]; then
    echo "${name} returned HTTP ${status}; expected ${expected_status}." >&2
    sed -n '1,40p' "${work_dir}/${name}.body" >&2
    exit 1
  fi

  if ! grep -qi '^x-content-type-options:[[:space:]]*nosniff' "${work_dir}/${name}.headers"; then
    echo "${name} is missing X-Content-Type-Options: nosniff." >&2
    exit 1
  fi

  if ! grep -qi '^x-request-id:[[:space:]]*[^[:space:]]' "${work_dir}/${name}.headers"; then
    echo "${name} is missing X-Request-ID." >&2
    exit 1
  fi
}

fetch portal "${portal_url}/" 200
fetch admin "${admin_url}/login" 200
fetch live "${api_url}/api/v1/health/live" 200
fetch ready "${api_url}/api/v1/health/ready" 200
fetch version "${api_url}/api/v1/version" 200
fetch unauthorized "${api_url}/api/v1/auth/me" 401

python3 - \
  "${work_dir}/live.body" \
  "${work_dir}/ready.body" \
  "${work_dir}/version.body" \
  "${work_dir}/unauthorized.body" \
  "${FLEXSCHOOLS_RELEASE_SHA:-}" <<'PY'
import json
import sys
from pathlib import Path

live_path, ready_path, version_path, unauthorized_path, expected_sha = sys.argv[1:]

live = json.loads(Path(live_path).read_text())
ready = json.loads(Path(ready_path).read_text())
version = json.loads(Path(version_path).read_text())
unauthorized = json.loads(Path(unauthorized_path).read_text())

if live.get("status") not in {"ok", "live"}:
    raise SystemExit("Liveness response is not healthy.")
if ready.get("status") not in {"ok", "ready"}:
    raise SystemExit("Readiness response is not healthy.")
if expected_sha and version.get("release_sha") != expected_sha:
    raise SystemExit("Version endpoint does not match the expected release SHA.")

error = unauthorized.get("error")
if not isinstance(error, dict):
    raise SystemExit("Unauthorized response does not use the error envelope.")
for key in ("code", "message", "details", "request_id"):
    if key not in error:
        raise SystemExit(f"Unauthorized error is missing {key}.")
PY

echo "Public production smoke tests passed."
