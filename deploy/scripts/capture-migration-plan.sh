#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
  echo "Usage: $0 <release-env-file> <output-file>" >&2
  exit 64
fi

release_env="$(realpath "$1")"
output_file="$2"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
compose_file="${script_dir}/../compose.production.yml"

"${script_dir}/validate-release-env.sh" "${release_env}"

if [[ "${output_file}" != /* ]]; then
  echo "Migration plan output must be an absolute path." >&2
  exit 64
fi

output_dir="$(dirname -- "${output_file}")"
mkdir -p "${output_dir}"
temporary_file="$(mktemp "${output_dir}/.migration-plan.XXXXXX")"
trap 'rm -f -- "${temporary_file}"' EXIT

docker compose \
  --env-file "${release_env}" \
  --file "${compose_file}" \
  --profile operations \
  run \
  --rm \
  --no-deps \
  migrate \
  python manage.py migrate --plan >"${temporary_file}"

if [[ ! -s "${temporary_file}" ]]; then
  echo "Django returned an empty migration plan." >&2
  exit 1
fi

chmod 0600 "${temporary_file}"
mv -f -- "${temporary_file}" "${output_file}"
trap - EXIT
echo "Migration plan captured at ${output_file}."
