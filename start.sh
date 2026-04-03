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

    local project_metadata_exists=0
    if [[ -f "pyproject.toml" || -f "setup.py" ]]; then
        project_metadata_exists=1
    fi

    if [[ ! -x "${venv_python}" ]]; then
        python3 -m venv "${venv_dir}"
    fi

    if ! "${venv_python}" -V >/dev/null 2>&1; then
        echo "Detected broken virtualenv interpreter at ${venv_python}; recreating .venv" >&2
        rm -rf "${venv_dir}"
        python3 -m venv "${venv_dir}"
    fi

    if [[ ! -f "${venv_dir}/.homeauto_bootstrapped" ]]; then
        "${venv_python}" -m pip install --upgrade pip >&2
        "${venv_python}" -m pip install -r requirements.txt >&2
        if [[ "${project_metadata_exists}" == "1" ]]; then
            "${venv_python}" -m pip install -e . >&2
        fi
        touch "${venv_dir}/.homeauto_bootstrapped"
    elif [[ "${HOMEAUTO_VENV_AUTO_UPDATE:-0}" == "1" ]]; then
        "${venv_python}" -m pip install --upgrade pip >&2
        "${venv_python}" -m pip install -r requirements.txt >&2
        if [[ "${project_metadata_exists}" == "1" ]]; then
            "${venv_python}" -m pip install -e . >&2
        fi
    fi

    echo "${venv_python}"
}

ensure_runtime_module() {
    local python_bin="$1"
    local module_name="$2"
    local package_name="$3"

    if ! "${python_bin}" -c "import ${module_name}" >/dev/null 2>&1; then
        "${python_bin}" -m pip install "${package_name}"
    fi
}

ENV_FILE="$(get_env_file)"
if [[ -f "${ENV_FILE}" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "${ENV_FILE}"
    set +a
fi

# Use WARNING as the default log level unless already provided
export LOG_LEVEL=${LOG_LEVEL:-WARNING}

PYTHON_BIN="$(ensure_local_venv)"
ensure_runtime_module "${PYTHON_BIN}" "gunicorn" "gunicorn"
exec "${PYTHON_BIN}" -m gunicorn "homeauto.wsgi:create_app()" \
    --bind "0.0.0.0:${HOMEAUTO_PORT:-5000}" \
    --workers "${GUNICORN_WORKERS:-1}" \
    --worker-class "${GUNICORN_WORKER_CLASS:-gevent}" \
    --threads "${GUNICORN_THREADS:-1}" \
    --log-level "${LOG_LEVEL,,}"
