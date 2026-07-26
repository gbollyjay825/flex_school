#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 4 ]]; then
  echo "Usage: $0 <portal-port> <admin-port> <api-port> <output-file>" >&2
  exit 64
fi

portal_port="$1"
admin_port="$2"
api_port="$3"
output_file="$4"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
template="${script_dir}/../nginx/flexschools-runtime.conf.template"

for port in "${portal_port}" "${admin_port}" "${api_port}"; do
  if [[ ! "${port}" =~ ^[0-9]{2,5}$ ]] || ((port < 1024 || port > 65535)); then
    echo "Invalid unprivileged loopback port: ${port}" >&2
    exit 65
  fi
done

if [[ "${portal_port}" == "${admin_port}" || "${portal_port}" == "${api_port}" || "${admin_port}" == "${api_port}" ]]; then
  echo "Portal, admin, and API ports must be distinct." >&2
  exit 65
fi

if [[ ! -f "${template}" ]]; then
  echo "Nginx template not found: ${template}" >&2
  exit 66
fi

output_dir="$(dirname -- "${output_file}")"
mkdir -p "${output_dir}"
temporary_file="$(mktemp "${output_dir}/.flexschools-nginx.XXXXXX")"
trap 'rm -f -- "${temporary_file}"' EXIT

sed \
  -e "s/__PORTAL_PORT__/${portal_port}/g" \
  -e "s/__ADMIN_PORT__/${admin_port}/g" \
  -e "s/__API_PORT__/${api_port}/g" \
  "${template}" >"${temporary_file}"

if grep -q '__[A-Z_][A-Z_]*__' "${temporary_file}"; then
  echo "Rendered Nginx configuration still contains placeholders." >&2
  exit 65
fi

chmod 0644 "${temporary_file}"
mv -f -- "${temporary_file}" "${output_file}"
trap - EXIT
