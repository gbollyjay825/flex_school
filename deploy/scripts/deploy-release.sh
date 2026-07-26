#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 8 ]]; then
  echo "Usage: $0 <release-env> <uat-json> <uat-signature> <uat-signer> <allowed-signers> <backup-evidence-json> <reviewed-migration-plan> <authenticated-smoke-json>" >&2
  exit 64
fi

release_env="$(realpath "$1")"
uat_json="$(realpath "$2")"
uat_signature="$(realpath "$3")"
uat_signer="$4"
allowed_signers="$(realpath "$5")"
backup_evidence="$(realpath "$6")"
reviewed_migration_plan="$(realpath "$7")"
authenticated_smoke_config="$(realpath "$8")"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
compose_file="${script_dir}/../compose.production.yml"
github_repository="${FLEXSCHOOLS_GITHUB_REPOSITORY:-gbollyjay825/flex_school}"
signer_workflow="${github_repository}/.github/workflows/release-images.yml"
enabled_site="${FLEXSCHOOLS_NGINX_ENABLED_SITE:-/etc/nginx/sites-enabled/flexschools}"
available_sites="${FLEXSCHOOLS_NGINX_AVAILABLE_DIR:-/etc/nginx/sites-available}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Production deployment must run as root." >&2
  exit 77
fi

for command_name in cmp curl diff docker gh install nginx python3 realpath seq stat systemctl tr; do
  if ! command -v "${command_name}" >/dev/null; then
    echo "Required deployment command is unavailable: ${command_name}" >&2
    exit 69
  fi
done

"${script_dir}/preflight-vm.sh" "${release_env}"

set -a
# shellcheck disable=SC1090
source "${release_env}"
set +a

"${script_dir}/verify-uat-signature.sh" \
  "${uat_json}" \
  "${uat_signature}" \
  "${uat_signer}" \
  "${allowed_signers}" \
  "${FLEXSCHOOLS_RELEASE_SHA}"

for evidence_file in \
  "${backup_evidence}" \
  "${reviewed_migration_plan}" \
  "${authenticated_smoke_config}"; do
  if [[ ! -f "${evidence_file}" || -L "${evidence_file}" ]]; then
    echo "Deployment evidence must be a regular, non-symlink file: ${evidence_file}" >&2
    exit 66
  fi
  evidence_mode="$(stat -c '%a' "${evidence_file}" 2>/dev/null || stat -f '%Lp' "${evidence_file}")"
  if [[ "${evidence_mode}" != "600" && "${evidence_mode}" != "400" ]]; then
    echo "Deployment evidence mode must be 0600 or 0400: ${evidence_file}" >&2
    exit 65
  fi
  evidence_uid="$(stat -c '%u' "${evidence_file}" 2>/dev/null || stat -f '%u' "${evidence_file}")"
  if [[ "${evidence_uid}" -ne 0 ]]; then
    echo "Production deployment evidence must be owned by root: ${evidence_file}" >&2
    exit 65
  fi
done

release_directory="/var/lib/flexschools/deployments/${FLEXSCHOOLS_RELEASE_SHA}"
install -d -m 0700 "${release_directory}"

"${script_dir}/verify-github-release-gates.py" \
  "${github_repository}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${release_directory}/github-release-gates.json"

for image in \
  "${FLEXSCHOOLS_API_IMAGE}" \
  "${FLEXSCHOOLS_PORTAL_IMAGE}" \
  "${FLEXSCHOOLS_ADMIN_IMAGE}"; do
  image_name="${image#ghcr.io/}"
  image_evidence_name="$(printf '%s' "${image_name}" | tr '/:@' '____')"
  gh attestation verify \
    "oci://${image}" \
    --repo "${github_repository}" \
    --signer-workflow "${signer_workflow}" \
    --source-digest "${FLEXSCHOOLS_RELEASE_SHA}" \
    --deny-self-hosted-runners \
    --format json >"${release_directory}/attestation-${image_evidence_name}.json"
  docker pull "${image}"
done

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  deploy-check

candidate_plan="${release_directory}/migration-plan.txt"
"${script_dir}/capture-migration-plan.sh" "${release_env}" "${candidate_plan}"
if ! cmp -s "${reviewed_migration_plan}" "${candidate_plan}"; then
  echo "Production migration plan differs from the reviewed plan." >&2
  diff -u "${reviewed_migration_plan}" "${candidate_plan}" >&2 || true
  exit 65
fi

"${script_dir}/verify-backup-evidence.py" \
  "${backup_evidence}" \
  "${FLEXSCHOOLS_RELEASE_SHA}"
install -m 0600 "${backup_evidence}" "${release_directory}/backup-evidence.json"

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  migrate

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  migrate \
  python \
  manage.py \
  configure_database_roles \
  --api-role \
  flexschools_api \
  --worker-role \
  flexschools_worker

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  migrate \
  python \
  manage.py \
  bootstrap_rbac \
  --with-admin

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  deploy-check \
  python \
  manage.py \
  check_providers \
  --probe

payment_token_file="${release_directory}/synthetic-payment-token"
container_smoke_config="/run/secrets/flexschools-authenticated-smoke.json"
container_release_directory="/run/flexschools-release-evidence"
docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  --user 0:0 \
  --volume "${authenticated_smoke_config}:${container_smoke_config}:ro" \
  --volume "${release_directory}:${container_release_directory}" \
  migrate \
  python \
  manage.py \
  provision_release_smoke \
  --config "${container_smoke_config}" \
  --payment-token-output "${container_release_directory}/synthetic-payment-token"

payment_token_mode="$(
  stat -c '%a' "${payment_token_file}" 2>/dev/null || stat -f '%Lp' "${payment_token_file}"
)"
payment_token_uid="$(
  stat -c '%u' "${payment_token_file}" 2>/dev/null || stat -f '%u' "${payment_token_file}"
)"
if [[ ! -f "${payment_token_file}" || -L "${payment_token_file}" ||
      "${payment_token_mode}" != "600" || "${payment_token_uid}" -ne 0 ]]; then
  echo "Provisioned payment token must be a root-owned 0600 regular file." >&2
  exit 65
fi

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  up \
  --detach \
  api worker beat portal admin

for service in api worker beat portal admin; do
  healthy="false"
  for _attempt in $(seq 1 60); do
    container_id="$(
      docker compose \
        --env-file "${release_env}" \
        --file "${compose_file}" \
        ps --quiet "${service}"
    )"
    if [[ -n "${container_id}" ]]; then
      container_state="$(
        docker inspect \
          --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
          "${container_id}"
      )"
      if [[ "${container_state}" == "healthy" || "${container_state}" == "running" ]]; then
        healthy="true"
        break
      fi
      if [[ "${container_state}" == "unhealthy" || "${container_state}" == "exited" ]]; then
        break
      fi
    fi
    sleep 5
  done
  if [[ "${healthy}" != "true" ]]; then
    echo "Candidate service did not become healthy: ${service}" >&2
    docker compose \
      --env-file "${release_env}" \
      --file "${compose_file}" \
      logs --tail 100 "${service}" >&2
    exit 1
  fi
done

"${script_dir}/smoke-candidate-authenticated.py" \
  "${authenticated_smoke_config}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${FLEXSCHOOLS_API_PORT}" \
  "${FLEXSCHOOLS_PORTAL_PORT}" \
  "${FLEXSCHOOLS_ADMIN_PORT}" \
  "${release_directory}/candidate-authenticated-smoke.json"

candidate_site="${available_sites}/flexschools-${FLEXSCHOOLS_RELEASE_SHA}"
"${script_dir}/render-nginx.sh" \
  "${FLEXSCHOOLS_PORTAL_PORT}" \
  "${FLEXSCHOOLS_ADMIN_PORT}" \
  "${FLEXSCHOOLS_API_PORT}" \
  "${candidate_site}"

if [[ ! -L "${enabled_site}" ]]; then
  echo "The enabled FlexSchools Nginx site must be a symlink: ${enabled_site}" >&2
  exit 65
fi
previous_site="$(readlink -f "${enabled_site}")"
next_link="${enabled_site}.next-${FLEXSCHOOLS_RELEASE_SHA}"
if [[ -e "${next_link}" || -L "${next_link}" ]]; then
  echo "Temporary Nginx link already exists: ${next_link}" >&2
  exit 65
fi

cutover_started="false"
restore_previous_site() {
  if [[ "${cutover_started}" == "true" ]]; then
    restore_link="${enabled_site}.restore-$$"
    ln -s "${previous_site}" "${restore_link}"
    mv -Tf "${restore_link}" "${enabled_site}"
    if nginx -t; then
      systemctl reload nginx
    fi
  fi
}
trap restore_previous_site ERR

ln -s "${candidate_site}" "${next_link}"
mv -Tf "${next_link}" "${enabled_site}"
cutover_started="true"
nginx -t
systemctl reload nginx

export FLEXSCHOOLS_RELEASE_SHA
"${script_dir}/smoke-public.sh"
"${script_dir}/smoke-flexfees.sh" \
  "https://api.flexschools.ng" \
  "${payment_token_file}"
"${script_dir}/smoke-authenticated.py" \
  "${authenticated_smoke_config}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${release_directory}/authenticated-smoke.json"
"${script_dir}/smoke-controlled-payment.py" \
  "https://api.flexschools.ng" \
  "${payment_token_file}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${release_directory}/controlled-production-payment.json"
"${script_dir}/monitor-release.py" \
  "${release_env}" \
  "${compose_file}" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${release_directory}/monitoring-window.json"

cutover_started="false"
trap - ERR

python3 - \
  "${release_directory}/deployment.json" \
  "${FLEXSCHOOLS_RELEASE_SHA}" \
  "${FLEXSCHOOLS_STACK_NAME}" \
  "${previous_site}" \
  "${candidate_site}" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

path, release_sha, stack_name, previous_site, candidate_site = sys.argv[1:]
document = {
    "release_sha": release_sha,
    "stack_name": stack_name,
    "deployed_at": datetime.now(timezone.utc).isoformat(),
    "operator_uid": os.getuid(),
    "previous_nginx_site": previous_site,
    "active_nginx_site": candidate_site,
    "status": "production_monitoring_passed",
    "retain_previous_until": "at least 24 hours after deployed_at",
}
Path(path).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
PY
chmod 0600 "${release_directory}/deployment.json"

echo "Release ${FLEXSCHOOLS_RELEASE_SHA} is live after the required monitoring window."
echo "Retain the prior stack and static release for at least 24 hours."
