#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 1 ]]; then
  echo "Usage: $0 <release-env-file>" >&2
  exit 64
fi

release_env="$(realpath "$1")"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
"${script_dir}/validate-release-env.sh" "${release_env}"

set -a
# shellcheck disable=SC1090
source "${release_env}"
set +a

if [[ "$(id -u)" -ne 0 ]]; then
  echo "VM preflight must run as root." >&2
  exit 77
fi

required_commands=(curl docker getent nginx openssl python3 ss)
for command_name in "${required_commands[@]}"; do
  if ! command -v "${command_name}" >/dev/null; then
    echo "Required VM command is unavailable: ${command_name}" >&2
    exit 69
  fi
done

python_version="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "Python 3.12 or newer is required for deployment tooling; found ${python_version}." >&2
  exit 69
fi

docker info >/dev/null
docker compose version >/dev/null
nginx -t

available_kib="$(df --output=avail / | tail -n 1 | tr -d ' ')"
if ((available_kib < 10 * 1024 * 1024)); then
  echo "At least 10 GiB of free root-disk capacity is required." >&2
  exit 69
fi

available_memory_kib="$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)"
if ((available_memory_kib < 2 * 1024 * 1024)); then
  echo "At least 2 GiB of available memory is required before deployment." >&2
  exit 69
fi

expected_ipv4="${FLEXSCHOOLS_PUBLIC_IPV4:-146.190.76.23}"
for domain in flexschools.ng admin.flexschools.ng api.flexschools.ng; do
  if ! getent ahostsv4 "${domain}" | awk '$2 == "STREAM" {print $1}' | sort -u | grep -Fxq "${expected_ipv4}"; then
    echo "${domain} does not resolve to ${expected_ipv4}." >&2
    exit 69
  fi
done

certificate="/etc/letsencrypt/live/flexschools.ng/fullchain.pem"
if [[ ! -r "${certificate}" ]]; then
  echo "TLS certificate is not readable: ${certificate}" >&2
  exit 69
fi

if ! openssl x509 -checkend 2592000 -noout -in "${certificate}"; then
  echo "TLS certificate expires within 30 days." >&2
  exit 69
fi

certificate_sans="$(openssl x509 -in "${certificate}" -noout -ext subjectAltName)"
for domain in flexschools.ng admin.flexschools.ng api.flexschools.ng; do
  if ! grep -Fq "DNS:${domain}" <<<"${certificate_sans}"; then
    echo "TLS certificate does not cover ${domain}." >&2
    exit 69
  fi
done

for port in "${FLEXSCHOOLS_PORTAL_PORT}" "${FLEXSCHOOLS_ADMIN_PORT}" "${FLEXSCHOOLS_API_PORT}"; do
  if ss -H -ltn "sport = :${port}" | grep -q .; then
    echo "Loopback release port ${port} is already in use." >&2
    exit 69
  fi
done

if [[ ! -L /var/www/flexschools/current ||
      ! -d "$(readlink -f /var/www/flexschools/current)" ]]; then
  echo "The existing static rollback release is not intact." >&2
  exit 69
fi

echo "Production VM preflight passed."
