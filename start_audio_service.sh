#!/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

get_env_file() {
    if [[ -n "${HOMEAUTO_ENV_FILE:-}" ]]; then
        echo "${HOMEAUTO_ENV_FILE}"
        return
    fi
    local config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
    echo "${config_home}/homeauto/.env"
}

ensure_local_venv() {
    local venv_dir=".venv"
    local venv_python="${venv_dir}/bin/python"

    if [[ ! -x "${venv_python}" ]]; then
        python3 -m venv "${venv_dir}"
    fi

    if ! "${venv_python}" -V >/dev/null 2>&1; then
        echo "Detected broken virtualenv interpreter at ${venv_python}; recreating .venv" >&2
        rm -rf "${venv_dir}"
        python3 -m venv "${venv_dir}"
    fi

    if [[ ! -f "${venv_dir}/.homeauto_bootstrapped" ]]; then
        "${venv_python}" -m pip install --upgrade pip
        "${venv_python}" -m pip install -r requirements.txt
        "${venv_python}" -m pip install -e .
        touch "${venv_dir}/.homeauto_bootstrapped"
    elif [[ "${HOMEAUTO_VENV_AUTO_UPDATE:-0}" == "1" ]]; then
        "${venv_python}" -m pip install --upgrade pip
        "${venv_python}" -m pip install -r requirements.txt
        "${venv_python}" -m pip install -e .
    fi

    echo "${venv_python}"
}

ENV_FILE="$(get_env_file)"
if [[ -f "${ENV_FILE}" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "${ENV_FILE}"
    set +a
fi
export AUDIO_SERVICE_PORT="${AUDIO_SERVICE_PORT:-5001}"

PYTHON_BIN="$(ensure_local_venv)"
exec "${PYTHON_BIN}" -m uvicorn audio_service.main:app \
    --host 0.0.0.0 \
    --port "${AUDIO_SERVICE_PORT}" \
    --log-level "${AUDIO_LOG_LEVEL:-info}"
