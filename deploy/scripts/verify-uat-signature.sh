#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 5 ]]; then
  echo "Usage: $0 <approval-json> <signature> <signer-identity> <allowed-signers> <release-sha>" >&2
  exit 64
fi

approval_json="$(realpath "$1")"
signature="$(realpath "$2")"
signer_identity="$3"
allowed_signers="$(realpath "$4")"
release_sha="$5"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

for command_name in realpath ssh-keygen; do
  if ! command -v "${command_name}" >/dev/null; then
    echo "Required signature-verification command is unavailable: ${command_name}" >&2
    exit 69
  fi
done

if [[ ! "${signer_identity}" =~ ^[A-Za-z0-9._@+-]{3,200}$ ]]; then
  echo "Signer identity contains unsupported characters." >&2
  exit 65
fi

for path in "${approval_json}" "${signature}" "${allowed_signers}"; do
  if [[ ! -f "${path}" || -L "${path}" ]]; then
    echo "UAT verification input must be a regular, non-symlink file: ${path}" >&2
    exit 66
  fi
done

if [[ "$(id -u)" -eq 0 ]]; then
  for path in "${approval_json}" "${signature}" "${allowed_signers}"; do
    if [[ "$(stat -c '%u' "${path}")" -ne 0 ]]; then
      echo "Production UAT verification inputs must be owned by root: ${path}" >&2
      exit 65
    fi
  done
fi

"${script_dir}/verify-uat-approval.py" "${approval_json}" "${release_sha}"

if ! ssh-keygen \
  -Y verify \
  -f "${allowed_signers}" \
  -I "${signer_identity}" \
  -n flexschools-uat \
  -s "${signature}" <"${approval_json}"; then
  echo "UAT approval signature verification failed." >&2
  exit 65
fi

echo "Signed UAT approval verification passed."
