#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"

if ! command -v python >/dev/null 2>&1; then
  echo "python is required to run the ESP32 firmware build helper." >&2
  exit 1
fi

cd "${repo_root}"

python -m homeauto.esp32.firmware "$@"
