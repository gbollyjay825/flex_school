#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
  echo "Usage: $0 <failed-release-env> <deployment-evidence-json>" >&2
  exit 64
fi

release_env="$(realpath "$1")"
deployment_evidence="$(realpath "$2")"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
compose_file="${script_dir}/../compose.production.yml"
enabled_site="${FLEXSCHOOLS_NGINX_ENABLED_SITE:-/etc/nginx/sites-enabled/flexschools}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Production rollback must run as root." >&2
  exit 77
fi

for command_name in curl docker nginx python3 realpath systemctl; do
  if ! command -v "${command_name}" >/dev/null; then
    echo "Required rollback command is unavailable: ${command_name}" >&2
    exit 69
  fi
done

"${script_dir}/validate-release-env.sh" "${release_env}"
set -a
# shellcheck disable=SC1090
source "${release_env}"
set +a

if [[ ! -f "${deployment_evidence}" || -L "${deployment_evidence}" ]]; then
  echo "Deployment evidence must be a regular, non-symlink file." >&2
  exit 66
fi
evidence_mode="$(stat -c '%a' "${deployment_evidence}" 2>/dev/null || stat -f '%Lp' "${deployment_evidence}")"
if [[ "${evidence_mode}" != "600" && "${evidence_mode}" != "400" ]]; then
  echo "Deployment evidence mode must be 0600 or 0400." >&2
  exit 65
fi

mapfile -t evidence_values < <(
  python3 - "${deployment_evidence}" "${FLEXSCHOOLS_RELEASE_SHA}" <<'PY'
import json
import sys
from pathlib import Path

path, expected_sha = sys.argv[1:]
document = json.loads(Path(path).read_text(encoding="utf-8"))
if document.get("release_sha") != expected_sha:
    raise SystemExit("Deployment evidence does not match the failed release SHA.")
for field in ("previous_nginx_site", "active_nginx_site"):
    value = document.get(field)
    if not isinstance(value, str) or not value.startswith("/"):
        raise SystemExit(f"Deployment evidence has invalid {field}.")
    print(value)
PY
)
previous_site="${evidence_values[0]:-}"
failed_site="${evidence_values[1]:-}"

if [[ ! -f "${previous_site}" || -L "${previous_site}" ]]; then
  echo "Recorded previous Nginx site is not an intact regular file: ${previous_site}" >&2
  exit 65
fi
if [[ ! -L "${enabled_site}" || "$(readlink -f "${enabled_site}")" != "${failed_site}" ]]; then
  echo "Enabled Nginx site no longer matches the failed deployment evidence." >&2
  exit 65
fi

rollback_link="${enabled_site}.rollback-${FLEXSCHOOLS_RELEASE_SHA}"
if [[ -e "${rollback_link}" || -L "${rollback_link}" ]]; then
  echo "Temporary rollback link already exists: ${rollback_link}" >&2
  exit 65
fi
ln -s "${previous_site}" "${rollback_link}"
mv -Tf "${rollback_link}" "${enabled_site}"
if ! nginx -t; then
  restore_link="${enabled_site}.failed-release-$$"
  ln -s "${failed_site}" "${restore_link}"
  mv -Tf "${restore_link}" "${enabled_site}"
  nginx -t
  echo "Previous Nginx configuration failed validation; failed release remains configured." >&2
  exit 1
fi
systemctl reload nginx

status="$(
  curl \
    --silent \
    --show-error \
    --location \
    --connect-timeout 5 \
    --max-time 20 \
    --output /dev/null \
    --write-out '%{http_code}' \
    https://flexschools.ng/
)"
if [[ "${status}" != "200" ]]; then
  echo "Restored public portal returned HTTP ${status}; leaving previous Nginx target active." >&2
  exit 1
fi

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  stop \
  --timeout 45 \
  beat worker api admin portal

rollback_record="$(dirname -- "${deployment_evidence}")/rollback.json"
python3 - \
  "${rollback_record}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${failed_site}" \
  "${previous_site}" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

path, failed_sha, failed_site, restored_site = sys.argv[1:]
document = {
    "failed_release_sha": failed_sha,
    "rolled_back_at": datetime.now(timezone.utc).isoformat(),
    "operator_uid": os.getuid(),
    "failed_nginx_site": failed_site,
    "restored_nginx_site": restored_site,
    "database_migration_reversed": False,
    "failed_stack_preserved": True,
    "public_portal_status": 200,
}
Path(path).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
PY
chmod 0600 "${rollback_record}"

echo "Application traffic was restored to ${previous_site}."
echo "No database migration or queued job was deleted; the failed stack is stopped and intact."
