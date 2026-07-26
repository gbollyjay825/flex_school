#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
  echo "Usage: $0 <api-base-url> <root-owned-payment-token-file>" >&2
  exit 64
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "FlexFees production smoke must run as root." >&2
  exit 77
fi

api_url="${1%/}"
token_file="$2"
if [[ "${api_url}" != https://* || "${token_file}" != /* ]]; then
  echo "A HTTPS API URL and absolute payment-token file are required." >&2
  exit 64
fi
if [[ ! -f "${token_file}" || -L "${token_file}" ]]; then
  echo "Payment-token input must be a regular, non-symlink file." >&2
  exit 66
fi
token_mode="$(stat -c '%a' "${token_file}" 2>/dev/null || stat -f '%Lp' "${token_file}")"
token_uid="$(stat -c '%u' "${token_file}" 2>/dev/null || stat -f '%u' "${token_file}")"
if [[ ("${token_mode}" != "600" && "${token_mode}" != "400") || "${token_uid}" -ne 0 ]]; then
  echo "Payment-token input must be root-owned with mode 0400 or 0600." >&2
  exit 65
fi

payment_token=""
IFS= read -r payment_token <"${token_file}" || true
if [[ "${#payment_token}" -lt 32 || "${#payment_token}" -gt 512 ||
      ! "${payment_token}" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo "Payment-token input has an invalid format." >&2
  exit 65
fi
line_count=0
while IFS= read -r _line; do
  line_count=$((line_count + 1))
done <"${token_file}"
if [[ "${line_count}" -ne 1 ]]; then
  echo "Payment-token input must contain exactly one newline-terminated token." >&2
  exit 65
fi

work_dir="$(mktemp -d)"
trap 'rm -rf -- "${work_dir}"' EXIT
payment_url="${api_url}/api/v1/public/payment-links/${payment_token}"
handoff_url="${payment_url}/flexfees-handoffs"
request_id="smoke-flexfees-$(date -u +%Y%m%dT%H%M%SZ)-$$"
idempotency_key="${request_id}"

# Secret-bearing URLs are supplied through curl's stdin configuration. They
# never appear in curl's process arguments or deployment logs.
curl_get() {
  local secret_url="$1"
  local output_path="$2"
  local status_path="$3"
  {
    printf 'url = "%s"\n' "${secret_url}"
    printf 'output = "%s"\n' "${output_path}"
    printf 'header = "X-Request-ID: %s"\n' "${request_id}"
    printf 'write-out = "%%{http_code}"\n'
    printf '%s\n' \
      'fail' \
      'silent' \
      'show-error' \
      'connect-timeout = 5' \
      'max-time = 20' \
      'max-redirs = 0' \
      'proto = "=https"' \
      'proto-redir = "=https"'
  } | curl --config - >"${status_path}"
}

curl_post() {
  local secret_url="$1"
  local output_path="$2"
  local status_path="$3"
  {
    printf 'url = "%s"\n' "${secret_url}"
    printf 'output = "%s"\n' "${output_path}"
    printf 'header = "X-Request-ID: %s"\n' "${request_id}"
    printf 'header = "Idempotency-Key: %s"\n' "${idempotency_key}"
    printf 'write-out = "%%{http_code}"\n'
    printf '%s\n' \
      'request = "POST"' \
      'header = "Content-Type: application/json"' \
      'data = "{}"' \
      'fail' \
      'silent' \
      'show-error' \
      'connect-timeout = 5' \
      'max-time = 20' \
      'max-redirs = 0' \
      'proto = "=https"' \
      'proto-redir = "=https"'
  } | curl --config - >"${status_path}"
}

curl_get "${payment_url}" "${work_dir}/before.json" "${work_dir}/before.status"
curl_post "${handoff_url}" "${work_dir}/handoff.json" "${work_dir}/handoff.status"
curl_get "${payment_url}" "${work_dir}/after.json" "${work_dir}/after.status"

python3 - \
  "${work_dir}/before.json" \
  "${work_dir}/handoff.json" \
  "${work_dir}/after.json" \
  "${work_dir}/before.status" \
  "${work_dir}/handoff.status" \
  "${work_dir}/after.status" <<'PY'
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

(
    before_path,
    handoff_path,
    after_path,
    before_status_path,
    handoff_status_path,
    after_status_path,
) = sys.argv[1:]
statuses = (
    Path(before_status_path).read_text(encoding="utf-8"),
    Path(handoff_status_path).read_text(encoding="utf-8"),
    Path(after_status_path).read_text(encoding="utf-8"),
)
if statuses != ("200", "201", "200"):
    raise SystemExit(f"FlexFees smoke returned unexpected HTTP statuses: {statuses!r}.")

before = json.loads(Path(before_path).read_text(encoding="utf-8"))
handoff = json.loads(Path(handoff_path).read_text(encoding="utf-8"))
after = json.loads(Path(after_path).read_text(encoding="utf-8"))

if handoff != {"url": "https://flexfees.lsq.app/"}:
    raise SystemExit("FlexFees handoff response is not the exact frozen contract.")

destination = urlsplit(handoff["url"])
if destination.query or destination.fragment:
    raise SystemExit("FlexFees destination contains a query string or fragment.")

if before != after:
    raise SystemExit(
        "FlexFees handoff changed the public invoice or school representation."
    )

invoice = before.get("invoice")
if not isinstance(invoice, dict):
    raise SystemExit("Public payment response is missing the invoice object.")
for field in ("id", "currency", "amount_due_kobo", "state"):
    if field not in invoice:
        raise SystemExit(f"Public payment invoice is missing {field}.")
PY

echo "FlexFees privacy and no-financial-mutation smoke test passed."
