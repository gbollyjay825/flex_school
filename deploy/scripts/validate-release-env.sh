#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 1 ]]; then
  echo "Usage: $0 <release-env-file>" >&2
  exit 64
fi

release_env="$1"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "${release_env}" || -L "${release_env}" ]]; then
  echo "Release environment must be a regular, non-symlink file: ${release_env}" >&2
  exit 66
fi
release_env_mode="$(stat -c '%a' "${release_env}" 2>/dev/null || stat -f '%Lp' "${release_env}")"
if [[ "${release_env_mode}" != "600" && "${release_env_mode}" != "400" ]]; then
  echo "Release environment mode must be 0600 or 0400, not ${release_env_mode}." >&2
  exit 65
fi
if [[ "$(id -u)" -eq 0 ]]; then
  release_env_uid="$(stat -c '%u' "${release_env}" 2>/dev/null || stat -f '%u' "${release_env}")"
  if [[ "${release_env_uid}" -ne 0 ]]; then
    echo "Production release environment must be owned by root: ${release_env}" >&2
    exit 65
  fi
fi

set -a
# shellcheck disable=SC1090
source "${release_env}"
set +a

required_release_keys=(
  FLEXSCHOOLS_STACK_NAME
  FLEXSCHOOLS_RELEASE_SHA
  FLEXSCHOOLS_API_IMAGE
  FLEXSCHOOLS_PORTAL_IMAGE
  FLEXSCHOOLS_ADMIN_IMAGE
  FLEXSCHOOLS_BACKEND_ENV
  FLEXSCHOOLS_API_ENV
  FLEXSCHOOLS_WORKER_ENV
  FLEXSCHOOLS_MIGRATION_ENV
  FLEXSCHOOLS_PORTAL_ENV
  FLEXSCHOOLS_ADMIN_ENV
  FLEXSCHOOLS_PORTAL_PORT
  FLEXSCHOOLS_ADMIN_PORT
  FLEXSCHOOLS_API_PORT
)

for key in "${required_release_keys[@]}"; do
  if [[ -z "${!key:-}" ]]; then
    echo "Missing release setting: ${key}" >&2
    exit 65
  fi
done

if [[ ! "${FLEXSCHOOLS_STACK_NAME}" =~ ^flexschools-(blue|green)$ ]]; then
  echo "FLEXSCHOOLS_STACK_NAME must be flexschools-blue or flexschools-green." >&2
  exit 65
fi

if [[ ! "${FLEXSCHOOLS_RELEASE_SHA}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "FLEXSCHOOLS_RELEASE_SHA must be a full lowercase Git SHA." >&2
  exit 65
fi

for image_key in FLEXSCHOOLS_API_IMAGE FLEXSCHOOLS_PORTAL_IMAGE FLEXSCHOOLS_ADMIN_IMAGE; do
  image_ref="${!image_key}"
  case "${image_key}" in
    FLEXSCHOOLS_API_IMAGE)
      expected_image_name="flexschools-api"
      ;;
    FLEXSCHOOLS_PORTAL_IMAGE)
      expected_image_name="flexschools-portal"
      ;;
    FLEXSCHOOLS_ADMIN_IMAGE)
      expected_image_name="flexschools-admin"
      ;;
  esac
  if [[ ! "${image_ref}" =~ ^ghcr\.io/[a-z0-9][a-z0-9_.-]*/${expected_image_name}@sha256:[0-9a-f]{64}$ ]]; then
    echo "${image_key} must be an exact lowercase GHCR digest reference for ${expected_image_name}." >&2
    exit 65
  fi
done

for port_key in FLEXSCHOOLS_PORTAL_PORT FLEXSCHOOLS_ADMIN_PORT FLEXSCHOOLS_API_PORT; do
  port="${!port_key}"
  if [[ ! "${port}" =~ ^[0-9]{2,5}$ ]] || ((port < 1024 || port > 65535)); then
    echo "${port_key} must be an unprivileged TCP port." >&2
    exit 65
  fi
done

if [[ "${FLEXSCHOOLS_PORTAL_PORT}" == "${FLEXSCHOOLS_ADMIN_PORT}" ||
      "${FLEXSCHOOLS_PORTAL_PORT}" == "${FLEXSCHOOLS_API_PORT}" ||
      "${FLEXSCHOOLS_ADMIN_PORT}" == "${FLEXSCHOOLS_API_PORT}" ]]; then
  echo "Release ports must be distinct." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_API_PORT}" == "8001" ||
      "${FLEXSCHOOLS_PORTAL_PORT}" == "8001" ||
      "${FLEXSCHOOLS_ADMIN_PORT}" == "8001" ]]; then
  echo "Port 8001 is reserved by an unrelated service on the production VM." >&2
  exit 65
fi

validate_secret_file() {
  local path="$1"
  local label="$2"
  local file_mode

  if [[ "${path}" != /* || ! -f "${path}" || -L "${path}" ]]; then
    echo "${label} must name an existing absolute, non-symlink file." >&2
    exit 66
  fi
  file_mode="$(stat -c '%a' "${path}" 2>/dev/null || stat -f '%Lp' "${path}")"
  if [[ "${file_mode}" != "600" && "${file_mode}" != "400" ]]; then
    echo "${label} mode must be 0600 or 0400, not ${file_mode}." >&2
    exit 65
  fi
  if [[ "$(id -u)" -eq 0 ]]; then
    local file_uid
    file_uid="$(stat -c '%u' "${path}" 2>/dev/null || stat -f '%u' "${path}")"
    if [[ "${file_uid}" -ne 0 ]]; then
      echo "${label} must be owned by root in production." >&2
      exit 65
    fi
  fi
}

reject_missing_or_placeholder() {
  local label="$1"
  shift
  local key
  local value
  local normalized_value

  for key in "$@"; do
    value="${!key:-}"
    normalized_value="$(printf '%s' "${value}" | tr '[:upper:]' '[:lower:]')"
    if [[ -z "${value}" || "${value}" == "REQUIRED" ||
          "${normalized_value}" == *"change_me"* ||
          "${normalized_value}" == *"placeholder"* ||
          "${normalized_value}" == *"example.invalid"* ||
          "${normalized_value}" == *"localhost"* ||
          "${normalized_value}" == *"mock"* ||
          "${normalized_value}" == "test" ||
          "${normalized_value}" == "dummy" ||
          "${normalized_value}" == "secret" ]]; then
      echo "${label} setting ${key} is missing or a placeholder." >&2
      exit 65
    fi
  done
}

validate_secret_file "${FLEXSCHOOLS_BACKEND_ENV}" "FLEXSCHOOLS_BACKEND_ENV"
validate_secret_file "${FLEXSCHOOLS_API_ENV}" "FLEXSCHOOLS_API_ENV"
validate_secret_file "${FLEXSCHOOLS_WORKER_ENV}" "FLEXSCHOOLS_WORKER_ENV"
validate_secret_file "${FLEXSCHOOLS_MIGRATION_ENV}" "FLEXSCHOOLS_MIGRATION_ENV"
validate_secret_file "${FLEXSCHOOLS_PORTAL_ENV}" "FLEXSCHOOLS_PORTAL_ENV"
validate_secret_file "${FLEXSCHOOLS_ADMIN_ENV}" "FLEXSCHOOLS_ADMIN_ENV"

set -a
# shellcheck disable=SC1090
source "${FLEXSCHOOLS_BACKEND_ENV}"
set +a

required_backend_keys=(
  DJANGO_SETTINGS_MODULE
  FLEXSCHOOLS_ENVIRONMENT
  FLEXSCHOOLS_SECRET_KEY
  FLEXSCHOOLS_ALLOWED_HOSTS
  FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS
  FLEXSCHOOLS_CORS_ALLOWED_ORIGINS
  FLEXSCHOOLS_TRUSTED_PROXY_CIDRS
  FLEXSCHOOLS_REDIS_URL
  FLEXSCHOOLS_AUTH0_ISSUER
  FLEXSCHOOLS_AUTH0_AUDIENCE
  FLEXSCHOOLS_AUTH0_JWKS_URL
  FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL
  FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT
  FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME
  FLEXSCHOOLS_METRICS_TOKEN
  FLEXSCHOOLS_STORAGE_ACCESS_KEY
  FLEXSCHOOLS_STORAGE_SECRET_KEY
  FLEXSCHOOLS_STORAGE_BUCKET
  FLEXSCHOOLS_STORAGE_ENDPOINT_URL
  FLEXSCHOOLS_STORAGE_REGION
  FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION
  FLEXSCHOOLS_PAYSTACK_SECRET_KEY
  FLEXSCHOOLS_PAYSTACK_CALLBACK_URL
  FLEXSCHOOLS_PORTAL_BASE_URL
  FLEXSCHOOLS_CLAMAV_HOST
  FLEXSCHOOLS_CLAMAV_PORT
  FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS
  FLEXSCHOOLS_RECEIPT_MAX_BYTES
  FLEXSCHOOLS_RESEND_API_KEY
  FLEXSCHOOLS_RESEND_WEBHOOK_SECRET
  FLEXSCHOOLS_RESEND_FROM_EMAIL
  FLEXSCHOOLS_META_ACCESS_TOKEN
  FLEXSCHOOLS_META_PHONE_NUMBER_ID
  FLEXSCHOOLS_META_APP_SECRET
  FLEXSCHOOLS_META_VERIFY_TOKEN
  FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON
  FLEXSCHOOLS_SUPPORT_EMAIL
  FLEXSCHOOLS_PROVIDER_MODE
  FLEXSCHOOLS_FLEXFEES_URL
)
reject_missing_or_placeholder "Backend" "${required_backend_keys[@]}"
printf '%s' "${FLEXSCHOOLS_TRUSTED_PROXY_CIDRS}" |
  "${script_dir}/validate-trusted-proxies.py"

if [[ "${DJANGO_SETTINGS_MODULE}" != "flexschools.settings.production" ]]; then
  echo "DJANGO_SETTINGS_MODULE must be flexschools.settings.production." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_ENVIRONMENT}" != "production" ]]; then
  echo "FLEXSCHOOLS_ENVIRONMENT must be production." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_PROVIDER_MODE}" != "live" ]]; then
  echo "FLEXSCHOOLS_PROVIDER_MODE must be live." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_STORAGE_BACKEND:-}" != "s3" ]]; then
  echo "FLEXSCHOOLS_STORAGE_BACKEND must be s3." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION}" != "AES256" &&
      "${FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION}" != "aws:kms" ]]; then
  echo "FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION must be AES256 or aws:kms." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED:-}" != "false" ]]; then
  echo "FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED must be false." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_AUTH0_ISSUER}" != https://* ||
      "${FLEXSCHOOLS_AUTH0_ISSUER}" == *"@"* ||
      "${FLEXSCHOOLS_AUTH0_ISSUER}" == *"?"* ||
      "${FLEXSCHOOLS_AUTH0_ISSUER}" == *"#"* ]]; then
  echo "Auth0 issuer must be a credential-free HTTPS URL." >&2
  exit 65
fi
expected_auth0_jwks="${FLEXSCHOOLS_AUTH0_ISSUER%/}/.well-known/jwks.json"
if [[ "${FLEXSCHOOLS_AUTH0_JWKS_URL}" != "${expected_auth0_jwks}" ]]; then
  echo "Auth0 JWKS URL must use the issuer origin and /.well-known/jwks.json path." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_REDIS_URL}" != rediss://* ]]; then
  echo "Production managed Redis must use TLS (rediss://)." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_STORAGE_ENDPOINT_URL}" != https://* ]]; then
  echo "Object storage endpoint must use HTTPS." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_FLEXFEES_URL}" != "https://flexfees.lsq.app/" ]]; then
  echo "FlexFees handoff URL must be exactly https://flexfees.lsq.app/." >&2
  exit 65
fi

if ((${#FLEXSCHOOLS_SECRET_KEY} < 50)); then
  echo "FLEXSCHOOLS_SECRET_KEY must contain at least 50 characters." >&2
  exit 65
fi

for key in FLEXSCHOOLS_METRICS_TOKEN FLEXSCHOOLS_RESEND_WEBHOOK_SECRET \
  FLEXSCHOOLS_META_APP_SECRET FLEXSCHOOLS_META_VERIFY_TOKEN; do
  value="${!key}"
  if ((${#value} < 32)); then
    echo "${key} must contain at least 32 characters." >&2
    exit 65
  fi
done

if [[ "${FLEXSCHOOLS_PAYSTACK_SECRET_KEY}" != sk_live_* ]]; then
  echo "FLEXSCHOOLS_PAYSTACK_SECRET_KEY must be a live Paystack secret key." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_RESEND_API_KEY}" != re_* ]]; then
  echo "FLEXSCHOOLS_RESEND_API_KEY does not have the expected live-key prefix." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_PAYSTACK_CALLBACK_URL%/}" != "https://flexschools.ng/payments/callback" ]]; then
  echo "Paystack callback URL must use the fixed production portal callback." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_PORTAL_BASE_URL%/}" != "https://flexschools.ng" ]]; then
  echo "Invitation portal URL must use the fixed production portal origin." >&2
  exit 65
fi

if [[ ! "${FLEXSCHOOLS_CLAMAV_PORT}" =~ ^[0-9]+$ ]] ||
   ((FLEXSCHOOLS_CLAMAV_PORT < 1 || FLEXSCHOOLS_CLAMAV_PORT > 65535)); then
  echo "FLEXSCHOOLS_CLAMAV_PORT must be a valid TCP port." >&2
  exit 65
fi
if [[ ! "${FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS must be numeric." >&2
  exit 65
fi
if [[ ! "${FLEXSCHOOLS_RECEIPT_MAX_BYTES}" =~ ^[0-9]+$ ]] ||
   ((FLEXSCHOOLS_RECEIPT_MAX_BYTES < 1024 ||
      FLEXSCHOOLS_RECEIPT_MAX_BYTES > 10485760)); then
  echo "FLEXSCHOOLS_RECEIPT_MAX_BYTES must be between 1 KiB and 10 MiB." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_ALLOWED_HOSTS}" != *"api.flexschools.ng"* ||
      "${FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS}" != *"https://flexschools.ng"* ||
      "${FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS}" != *"https://admin.flexschools.ng"* ||
      "${FLEXSCHOOLS_CORS_ALLOWED_ORIGINS}" != *"https://flexschools.ng"* ||
      "${FLEXSCHOOLS_CORS_ALLOWED_ORIGINS}" != *"https://admin.flexschools.ng"* ]]; then
  echo "Production host, CSRF, and CORS allowlists are incomplete." >&2
  exit 65
fi

api_auth0_audience="${FLEXSCHOOLS_AUTH0_AUDIENCE}"

read_database_url() {
  local path="$1"
  local expected_role="$2"
  local expected_runtime_role="$3"
  local label="$4"
  local FLEXSCHOOLS_DATABASE_URL=""
  local FLEXSCHOOLS_RUNTIME_ROLE=""
  local value

  set -a
  # shellcheck disable=SC1090
  source "${path}"
  set +a
  value="${FLEXSCHOOLS_DATABASE_URL}"
  if [[ "${FLEXSCHOOLS_RUNTIME_ROLE}" != "${expected_runtime_role}" ]]; then
    echo "${label} environment must set FLEXSCHOOLS_RUNTIME_ROLE=${expected_runtime_role}." >&2
    exit 65
  fi
  reject_database_url "${value}" "${expected_role}" "${label}"
  printf '%s' "${value}"
}

reject_database_url() {
  local value="$1"
  local expected_role="$2"
  local label="$3"

  if ! printf '%s' "${value}" |
    "${script_dir}/validate-database-url.py" "${expected_role}" "${label}"; then
    exit 65
  fi
}

api_database_url="$(
  read_database_url "${FLEXSCHOOLS_API_ENV}" "flexschools_api" "api" "API"
)"
worker_database_url="$(
  read_database_url \
    "${FLEXSCHOOLS_WORKER_ENV}" \
    "flexschools_worker" \
    "worker" \
    "Worker"
)"
migration_database_url="$(
  read_database_url \
    "${FLEXSCHOOLS_MIGRATION_ENV}" \
    "flexschools_owner" \
    "migration" \
    "Migration"
)"
if [[ "${api_database_url}" == "${worker_database_url}" ||
      "${api_database_url}" == "${migration_database_url}" ||
      "${worker_database_url}" == "${migration_database_url}" ]]; then
  echo "API, worker, and migration database URLs must be distinct." >&2
  exit 65
fi

set -a
# shellcheck disable=SC1090
source "${FLEXSCHOOLS_PORTAL_ENV}"
set +a

required_portal_keys=(
  APP_BASE_URL
  DJANGO_API_BASE_URL
  AUTH0_DOMAIN
  AUTH0_AUDIENCE
  AUTH0_CLIENT_ID
  AUTH0_CLIENT_SECRET
  AUTH0_SECRET
)
reject_missing_or_placeholder "Portal" "${required_portal_keys[@]}"

if [[ "${APP_BASE_URL%/}" != "https://flexschools.ng" ||
      "${DJANGO_API_BASE_URL%/}" != "https://api.flexschools.ng" ]]; then
  echo "Portal base URLs must use the production FlexSchools origins." >&2
  exit 65
fi
if [[ ! "${AUTH0_SECRET}" =~ ^[0-9a-fA-F]{64}$ ]]; then
  echo "Portal AUTH0_SECRET must be 64 hexadecimal characters." >&2
  exit 65
fi
if ((${#AUTH0_CLIENT_SECRET} < 32)); then
  echo "Portal AUTH0_CLIENT_SECRET must contain at least 32 characters." >&2
  exit 65
fi
if [[ "${AUTH0_AUDIENCE}" != "${api_auth0_audience}" ]]; then
  echo "Portal Auth0 audience must match the Django API audience." >&2
  exit 65
fi

portal_auth0_client_id="${AUTH0_CLIENT_ID}"
portal_auth0_client_secret="${AUTH0_CLIENT_SECRET}"
portal_auth0_secret="${AUTH0_SECRET}"

set -a
# shellcheck disable=SC1090
source "${FLEXSCHOOLS_ADMIN_ENV}"
set +a

required_admin_keys=(
  FLEXSCHOOLS_DEPLOYMENT_ENV
  APP_BASE_URL
  FLEXSCHOOLS_API_BASE_URL
  AUTH0_DOMAIN
  AUTH0_AUDIENCE
  AUTH0_CLIENT_ID
  AUTH0_CLIENT_SECRET
  AUTH0_SECRET
)
reject_missing_or_placeholder "Admin" "${required_admin_keys[@]}"

if [[ -n "${NODE_ENV:-}" && "${NODE_ENV}" != "production" ]]; then
  echo "Admin NODE_ENV must be production when explicitly configured." >&2
  exit 65
fi
if [[ -n "${FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS:-}" ]]; then
  echo "FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS must not be defined in production." >&2
  exit 65
fi

if [[ "${FLEXSCHOOLS_DEPLOYMENT_ENV}" != "production" ||
      "${APP_BASE_URL%/}" != "https://admin.flexschools.ng" ||
      "${FLEXSCHOOLS_API_BASE_URL%/}" != "https://api.flexschools.ng/api/v1" ]]; then
  echo "Admin environment and base URLs must use the production FlexSchools origins." >&2
  exit 65
fi
if [[ ! "${AUTH0_SECRET}" =~ ^[0-9a-fA-F]{64}$ ]]; then
  echo "Admin AUTH0_SECRET must be 64 hexadecimal characters." >&2
  exit 65
fi
if ((${#AUTH0_CLIENT_SECRET} < 32)); then
  echo "Admin AUTH0_CLIENT_SECRET must contain at least 32 characters." >&2
  exit 65
fi
if [[ "${AUTH0_AUDIENCE}" != "${api_auth0_audience}" ]]; then
  echo "Admin Auth0 audience must match the Django API audience." >&2
  exit 65
fi
if [[ "${AUTH0_CLIENT_ID}" == "${portal_auth0_client_id}" ||
      "${AUTH0_CLIENT_SECRET}" == "${portal_auth0_client_secret}" ||
      "${AUTH0_SECRET}" == "${portal_auth0_secret}" ]]; then
  echo "Portal and admin Auth0 applications and session secrets must be distinct." >&2
  exit 65
fi

echo "Release and service-specific environment validation passed."
