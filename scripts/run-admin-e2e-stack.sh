#!/usr/bin/env bash

set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
admin_port="${ADMIN_E2E_PORT:-3510}"
api_port="${ADMIN_E2E_API_PORT:-8510}"
admin_url="http://127.0.0.1:${admin_port}"
api_url="http://127.0.0.1:${api_port}"
artifact_dir="${repo_root}/test-results/admin-e2e-runtime"
e2e_temp_dir="$(mktemp -d "${TMPDIR:-/tmp}/flexschools-admin-e2e.XXXXXX")"
database_path="${e2e_temp_dir}/admin-e2e.sqlite3"
database_url="${FLEXSCHOOLS_ADMIN_E2E_DATABASE_URL:-sqlite:///${database_path}}"
manifest_path="${artifact_dir}/seed.json"
backend_pid=""
admin_pid=""

mkdir -p "${artifact_dir}"

cleanup() {
  trap - EXIT INT TERM
  if [[ -n "${admin_pid}" ]] && kill -0 "${admin_pid}" 2>/dev/null; then
    kill "${admin_pid}" 2>/dev/null || true
  fi
  if [[ -n "${backend_pid}" ]] && kill -0 "${backend_pid}" 2>/dev/null; then
    kill "${backend_pid}" 2>/dev/null || true
  fi
  [[ -n "${admin_pid}" ]] && wait "${admin_pid}" 2>/dev/null || true
  [[ -n "${backend_pid}" ]] && wait "${backend_pid}" 2>/dev/null || true
  case "${e2e_temp_dir}" in
    "${TMPDIR:-/tmp}"/flexschools-admin-e2e.*) rm -rf -- "${e2e_temp_dir}" ;;
  esac
}
trap cleanup EXIT INT TERM

python_bin="${FLEXSCHOOLS_ADMIN_E2E_PYTHON:-${FLEXSCHOOLS_E2E_PYTHON:-}}"
if [[ -z "${python_bin}" ]]; then
  for candidate in \
    "${repo_root}/backend/.venv/bin/python" \
    "${repo_root}/.venv/bin/python" \
    "/private/tmp/flexschools-review-venv/bin/python"; do
    if [[ -x "${candidate}" ]]; then
      python_bin="${candidate}"
      break
    fi
  done
fi
if [[ -z "${python_bin}" ]]; then
  python_bin="$(command -v python3 || true)"
fi
if [[ -z "${python_bin}" ]] || ! "${python_bin}" -c \
  'import django, sys; raise SystemExit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
  echo "A Python 3.12 environment with the backend dependencies is required." >&2
  echo "Set FLEXSCHOOLS_ADMIN_E2E_PYTHON=/absolute/path/to/python." >&2
  exit 2
fi

export DJANGO_SETTINGS_MODULE="flexschools.settings.test"
export FLEXSCHOOLS_ENVIRONMENT="test"
export FLEXSCHOOLS_DEBUG="false"
export FLEXSCHOOLS_SECRET_KEY="admin-e2e-only-secret-key-never-valid-in-production"
export FLEXSCHOOLS_DATABASE_URL="${database_url}"
if [[ -n "${FLEXSCHOOLS_ADMIN_E2E_DATABASE_URL:-}" ]]; then
  export FLEXSCHOOLS_E2E_ALLOW_POSTGRES="1"
fi
export FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED="true"
# All role projects share this backend and intentionally exercise many
# separately authorised routes in well under a minute.
export FLEXSCHOOLS_RATE_AUTH="3000/min"
export FLEXSCHOOLS_ALLOWED_HOSTS="127.0.0.1,localhost"
export FLEXSCHOOLS_CORS_ALLOWED_ORIGINS="${admin_url}"
export FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS="${admin_url}"
export FLEXSCHOOLS_PROVIDER_MODE="disabled"
export FLEXSCHOOLS_STORAGE_BACKEND="filesystem"
export FLEXSCHOOLS_METRICS_TOKEN="admin-e2e-metrics-token"

(
  cd "${repo_root}/backend"
  "${python_bin}" manage.py migrate --noinput
  "${python_bin}" manage.py seed_e2e --manifest "${manifest_path}"
  "${python_bin}" manage.py seed_admin_operations_e2e
)

(
  cd "${repo_root}/backend"
  exec "${python_bin}" manage.py runserver "127.0.0.1:${api_port}" --noreload
) >"${artifact_dir}/django.log" 2>&1 &
backend_pid="$!"

wait_for_url() {
  local name="$1"
  local url="$2"
  local pid="$3"
  local attempts=0
  until curl --fail --silent --show-error --max-time 2 "${url}" >/dev/null; do
    attempts=$((attempts + 1))
    if ! kill -0 "${pid}" 2>/dev/null; then
      echo "${name} stopped before becoming ready; see ${artifact_dir}." >&2
      return 1
    fi
    if [[ "${attempts}" -ge 120 ]]; then
      echo "Timed out waiting for ${name} at ${url}; see ${artifact_dir}." >&2
      return 1
    fi
    sleep 0.5
  done
}

wait_for_url "Django" "${api_url}/api/v1/health/ready" "${backend_pid}"

(
  cd "${repo_root}/admin"
  export NODE_ENV="development"
  export FLEXSCHOOLS_DEPLOYMENT_ENV="test"
  export FLEXSCHOOLS_API_BASE_URL="${api_url}/api/v1"
  export FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS="1"
  export AUTH0_DOMAIN="tenant.flexschools.local"
  export AUTH0_CLIENT_ID="admin-e2e-client"
  export AUTH0_CLIENT_SECRET="admin-e2e-client-secret"
  export AUTH0_SECRET="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  export AUTH0_AUDIENCE="https://api.flexschools.local"
  export APP_BASE_URL="${admin_url}"
  exec npm run dev -- --hostname 127.0.0.1 --port "${admin_port}"
) >"${artifact_dir}/next.log" 2>&1 &
admin_pid="$!"

wait_for_url "Admin Next.js" "${admin_url}/login" "${admin_pid}"
echo "FlexSchools admin E2E stack ready: admin=${admin_url} api=${api_url}"

while true; do
  if ! kill -0 "${backend_pid}" 2>/dev/null; then
    wait "${backend_pid}"
    exit $?
  fi
  if ! kill -0 "${admin_pid}" 2>/dev/null; then
    wait "${admin_pid}"
    exit $?
  fi
  sleep 1
done
