#!/usr/bin/env bash
cd "$(dirname "$0")" || exit
APP_HOME="$(pwd)"

ASSUME_YES=0
CLI_INTERFACE=""
CLI_IP=""

set -u

LOG_DIR="logs"
mkdir -p "$LOG_DIR" 2>/dev/null || true
LOG_FILE="$LOG_DIR/install_$(date '+%Y%m%d_%H%M%S').log"
if ! : >> "$LOG_FILE" 2>/dev/null; then
  LOG_FILE="${TMPDIR:-/tmp}/homeauto_install_$(date '+%Y%m%d_%H%M%S').log"
  echo "Logging to $LOG_FILE (fallback: unable to write to ${APP_HOME}/${LOG_DIR})"
else
  echo "Logging to $LOG_FILE"
fi
exec > >(tee -a "$LOG_FILE") 2>&1

# Base application directory and user
APP_HOME="$(cd "$(dirname "$0")" && pwd)"
APP_USER=${APP_USER:-$(logname 2>/dev/null || whoami)}

# Track status of components
declare -A STATUSES
declare -A CODES
declare -A LOGS
declare -A NON_ZERO_CODES

CURRENT_COMPONENT=""
WHISPER_INSTALLED_BIN=""

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

usage() {
  cat <<'EOF'
Usage: ./install.sh [--yes] [--interface <iface>] [--ip <addr>]

Options:
  --yes, -y          Automatically answer 'yes' to all prompts.
  --interface <iface>  Network interface to record in service configurations.
  --ip <addr>        IP address to record in service configurations.
  --help, -h         Show this help message.
EOF
}

require_bin() {
  local name="$1"
  local path
  if ! path=$(command -v "$name" 2>/dev/null); then
    log "ERROR: Required executable '$name' not found in PATH. Install it and re-run install.sh."
    exit 1
  fi
  echo "$path"
}

resolve_python_bin() {
  local venv_python="${APP_HOME}/.venv/bin/python"
  if [ -x "$venv_python" ]; then
    echo "$venv_python"
    return 0
  fi
  require_bin python3
}

is_debian_like() {
  if [ -f /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    if [[ "${ID:-}" =~ ^(debian|ubuntu)$ ]]; then
      return 0
    fi
    if [[ "${ID_LIKE:-}" == *debian* || "${ID_LIKE:-}" == *ubuntu* ]]; then
      return 0
    fi
  fi
  return 1
}

apt_version_ok() {
  local version
  version=$(apt-get --version 2>/dev/null | head -n1 | awk '{print $2}')
  if [ -z "$version" ]; then
    return 1
  fi
  if command -v dpkg >/dev/null 2>&1; then
    dpkg --compare-versions "$version" ge "1.6.0"
    return $?
  fi
  return 1
}

install_arduino_cli_fallback() {
  local tmp_dir
  local download_cmd
  local installer_url
  local installer

  tmp_dir=$(mktemp -d)
  installer_url="https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh"
  installer="${tmp_dir}/install-arduino-cli.sh"

  if command -v curl >/dev/null 2>&1; then
    download_cmd="curl -fsSL \"$installer_url\" -o \"$installer\""
  elif command -v wget >/dev/null 2>&1; then
    download_cmd="wget -qO \"$installer\" \"$installer_url\""
  else
    log "ERROR: curl or wget is required to download Arduino CLI."
    return 1
  fi

  log "Downloading Arduino CLI installer from ${installer_url}"
  run_cmd "$download_cmd" || { rm -rf "$tmp_dir"; return 1; }
  run_cmd "cd \"$tmp_dir\" && sh \"$installer\"" || { rm -rf "$tmp_dir"; return 1; }

  if [ ! -f "${tmp_dir}/bin/arduino-cli" ]; then
    log "ERROR: Arduino CLI binary not found after extraction."
    rm -rf "$tmp_dir"
    return 1
  fi

  run_cmd "sudo install -m 0755 \"${tmp_dir}/bin/arduino-cli\" /usr/local/bin/arduino-cli" || {
    rm -rf "$tmp_dir"
    return 1
  }

  rm -rf "$tmp_dir"
  return 0
}

install_arduino_cli() {
  if command -v arduino-cli >/dev/null 2>&1; then
    log "Arduino CLI already installed at $(command -v arduino-cli)"
    return 0
  fi

  if is_debian_like && command -v apt-get >/dev/null 2>&1; then
    if apt_version_ok; then
      if apt-cache show arduino-cli >/dev/null 2>&1; then
        log "Installing Arduino CLI via apt"
        run_cmd "sudo apt-get update" || return 1
        run_cmd "sudo apt-get install -y arduino-cli" || return 1
        return 0
      else
        log "Arduino CLI not available in apt repositories; using fallback installer."
      fi
    else
      log "apt is missing or too old; using fallback installer."
    fi
  else
    log "apt-get not available or not a Debian/Ubuntu system; using fallback installer."
  fi

  install_arduino_cli_fallback
}

log_arduino_cli_status() {
  if command -v arduino-cli >/dev/null 2>&1; then
    log "Arduino CLI detected at $(command -v arduino-cli)"
    if arduino-cli core list 2>/dev/null | awk '{print $1}' | grep -q '^esp32:esp32$'; then
      log "ESP32 core detected in Arduino CLI."
    else
      log "ESP32 core not detected in Arduino CLI."
    fi
  else
    log "Arduino CLI not detected."
  fi
}

build_whisper_cpp() {
  local repo_dir="${APP_HOME}/whisper.cpp"
  local temp_dir=""
  local built_bin=""

  if [ ! -d "$repo_dir" ]; then
    run_cmd "git clone https://github.com/ggerganov/whisper.cpp.git \"$repo_dir\"" || return 1
  fi

  if run_cmd "(cd \"$repo_dir\" && make)"; then
    if [ -f "$repo_dir/main" ]; then
      WHISPER_INSTALLED_BIN="$repo_dir/main"
    elif [ -f "$repo_dir/build/bin/whisper-cli" ]; then
      WHISPER_INSTALLED_BIN="$repo_dir/build/bin/whisper-cli"
    fi
    return 0
  fi

  log "Direct whisper.cpp build failed; retrying in a temporary writable directory"
  temp_dir=$(mktemp -d)

  run_cmd "git clone --depth 1 https://github.com/ggerganov/whisper.cpp.git \"$temp_dir/whisper.cpp\"" || {
    rm -rf "$temp_dir"
    return 1
  }

  run_cmd "(cd \"$temp_dir/whisper.cpp\" && make)" || {
    rm -rf "$temp_dir"
    return 1
  }

  if [ -f "$temp_dir/whisper.cpp/main" ]; then
    built_bin="$temp_dir/whisper.cpp/main"
  elif [ -f "$temp_dir/whisper.cpp/build/bin/whisper-cli" ]; then
    built_bin="$temp_dir/whisper.cpp/build/bin/whisper-cli"
  else
    log "ERROR: Whisper executable was not found after temporary build"
    rm -rf "$temp_dir"
    return 1
  fi

  if run_cmd "install -m 0755 \"$built_bin\" \"$repo_dir/main\""; then
    WHISPER_INSTALLED_BIN="$repo_dir/main"
  else
    log "Unable to write ${repo_dir}/main; installing whisper binary under ${APP_HOME}/bin instead"
    run_cmd "mkdir -p \"${APP_HOME}/bin\"" || {
      rm -rf "$temp_dir"
      return 1
    }
    run_cmd "install -m 0755 \"$built_bin\" \"${APP_HOME}/bin/whisper\"" || {
      rm -rf "$temp_dir"
      return 1
    }
    WHISPER_INSTALLED_BIN="${APP_HOME}/bin/whisper"
  fi

  rm -rf "$temp_dir"
  return 0
}


ensure_app_home_permissions() {
  local target_user="${APP_USER}"

  if [ -w "${APP_HOME}" ] && [ ! -d "${APP_HOME}/.venv" -o -w "${APP_HOME}/.venv" ]; then
    return 0
  fi

  log "Detected permission issues in ${APP_HOME}; attempting to repair ownership for ${target_user}"
  run_cmd "sudo chown -R ${target_user}:${target_user} \"${APP_HOME}\"" || return 1
}

ensure_python_venv_prereqs() {
  if ! is_debian_like; then
    return 0
  fi

  log "Ensuring python3-venv and python3-pip are installed"
  run_cmd "sudo apt-get update" || return 1
  run_cmd "sudo apt-get install -y python3-venv python3-pip" || return 1
}

bootstrap_venv_with_get_pip() {
  local venv_python="$1"
  local tmp_get_pip=""

  if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    log "ERROR: Neither curl nor wget is available to bootstrap pip into virtualenv."
    return 1
  fi

  tmp_get_pip=$(mktemp)
  if command -v curl >/dev/null 2>&1; then
    run_cmd "curl -fsSL https://bootstrap.pypa.io/get-pip.py -o \"${tmp_get_pip}\"" || {
      rm -f "$tmp_get_pip"
      return 1
    }
  else
    run_cmd "wget -qO \"${tmp_get_pip}\" https://bootstrap.pypa.io/get-pip.py" || {
      rm -f "$tmp_get_pip"
      return 1
    }
  fi

  run_cmd "\"${venv_python}\" \"${tmp_get_pip}\"" || {
    rm -f "$tmp_get_pip"
    return 1
  }

  rm -f "$tmp_get_pip"
  return 0
}

create_python_venv() {
  local venv_dir="$1"

  run_cmd "python3 -m venv \"${venv_dir}\""
  local code=$?
  if [ $code -eq 0 ]; then
    return 0
  fi

  log "Standard venv creation failed; retrying with --without-pip"
  run_cmd "python3 -m venv --without-pip \"${venv_dir}\"" || return 1

  if [ ! -x "${venv_dir}/bin/python" ]; then
    log "ERROR: virtualenv python missing at ${venv_dir}/bin/python after --without-pip creation"
    return 1
  fi

  bootstrap_venv_with_get_pip "${venv_dir}/bin/python" || return 1
  return 0
}

ensure_venv_pip() {
  local venv_python="$1"

  if "${venv_python}" -m pip --version >/dev/null 2>&1; then
    return 0
  fi

  log "pip is missing from virtualenv; attempting bootstrap via ensurepip"
  run_cmd "\"${venv_python}\" -m ensurepip --upgrade" || true

  if "${venv_python}" -m pip --version >/dev/null 2>&1; then
    return 0
  fi

  if is_debian_like; then
    log "pip still unavailable; reinstalling python3-venv/python3-pip and recreating virtualenv"
    ensure_python_venv_prereqs || return 1
    run_cmd "rm -rf \"${APP_HOME}/.venv\"" || return 1
    create_python_venv "${APP_HOME}/.venv" || return 1
    if [ -x "${APP_HOME}/.venv/bin/python" ] && "${APP_HOME}/.venv/bin/python" -m pip --version >/dev/null 2>&1; then
      return 0
    fi
  fi

  if [ -x "${APP_HOME}/.venv/bin/python" ]; then
    log "Attempting final pip bootstrap with get-pip.py"
    bootstrap_venv_with_get_pip "${APP_HOME}/.venv/bin/python" || true
    if "${APP_HOME}/.venv/bin/python" -m pip --version >/dev/null 2>&1; then
      return 0
    fi
  fi

  log "ERROR: pip is unavailable in ${venv_python}. Install python3-venv/python3-pip and retry."
  return 1
}


rewrite_start_scripts() {
  local python_bin="$1"

  local main_start="${APP_HOME}/start.sh"
  if [ -f "$main_start" ]; then
    log "Updating ${main_start} to use managed local virtualenv (resolved python: ${python_bin})"
    cat >"$main_start" <<'EOF'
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

ensure_venv_pip() {
    local venv_python="$1"

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        "${venv_python}" -m ensurepip --upgrade >/dev/null 2>&1 || true
    fi

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        local tmp_get_pip
        tmp_get_pip="$(mktemp)"
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "${tmp_get_pip}" || true
        elif command -v wget >/dev/null 2>&1; then
            wget -qO "${tmp_get_pip}" https://bootstrap.pypa.io/get-pip.py || true
        fi
        if [[ -s "${tmp_get_pip}" ]]; then
            "${venv_python}" "${tmp_get_pip}" >/dev/null 2>&1 || true
        fi
        rm -f "${tmp_get_pip}"
    fi

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        echo "ERROR: pip is unavailable in virtualenv (${venv_python}). Install python3-venv/python3-pip and retry." >&2
        return 1
    fi
}

ensure_local_venv() {
    local venv_dir=".venv"
    local venv_python="${venv_dir}/bin/python"

    if [[ ! -x "${venv_python}" ]]; then
        if ! python3 -m venv "${venv_dir}"; then
            python3 -m venv --without-pip "${venv_dir}"
        fi
    fi

    ensure_venv_pip "${venv_python}"

    if ! "${venv_python}" -V >/dev/null 2>&1; then
        echo "Detected broken virtualenv interpreter at ${venv_python}; recreating .venv" >&2
        rm -rf "${venv_dir}"
        if ! python3 -m venv "${venv_dir}"; then
            python3 -m venv --without-pip "${venv_dir}"
        fi
        ensure_venv_pip "${venv_python}"
    fi

    if [[ "${HOMEAUTO_VENV_AUTO_UPDATE:-0}" == "1" || ! -f "${venv_dir}/.homeauto_bootstrapped" ]]; then
        "${venv_python}" -m pip install --upgrade pip
        "${venv_python}" -m pip install -r requirements.txt
        "${venv_python}" -m pip install -e .
        touch "${venv_dir}/.homeauto_bootstrapped"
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
exec "${PYTHON_BIN}" -m gunicorn "homeauto.wsgi:create_app()"     --bind "0.0.0.0:${HOMEAUTO_PORT:-5000}"     --workers "${GUNICORN_WORKERS:-2}"     --worker-class "${GUNICORN_WORKER_CLASS:-gthread}"     --threads "${GUNICORN_THREADS:-4}"     --log-level "${LOG_LEVEL,,}"
EOF
    chmod +x "$main_start"
  else
    log "Warning: ${main_start} not found; skipping update"
  fi

  local audio_start="${APP_HOME}/start_audio_service.sh"
  if [ -f "$audio_start" ]; then
    log "Updating ${audio_start} to use managed local virtualenv (resolved python: ${python_bin})"
    cat >"$audio_start" <<'EOF'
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

ensure_venv_pip() {
    local venv_python="$1"

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        "${venv_python}" -m ensurepip --upgrade >/dev/null 2>&1 || true
    fi

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        local tmp_get_pip
        tmp_get_pip="$(mktemp)"
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "${tmp_get_pip}" || true
        elif command -v wget >/dev/null 2>&1; then
            wget -qO "${tmp_get_pip}" https://bootstrap.pypa.io/get-pip.py || true
        fi
        if [[ -s "${tmp_get_pip}" ]]; then
            "${venv_python}" "${tmp_get_pip}" >/dev/null 2>&1 || true
        fi
        rm -f "${tmp_get_pip}"
    fi

    if ! "${venv_python}" -m pip --version >/dev/null 2>&1; then
        echo "ERROR: pip is unavailable in virtualenv (${venv_python}). Install python3-venv/python3-pip and retry." >&2
        return 1
    fi
}

ensure_local_venv() {
    local venv_dir=".venv"
    local venv_python="${venv_dir}/bin/python"

    if [[ ! -x "${venv_python}" ]]; then
        if ! python3 -m venv "${venv_dir}"; then
            python3 -m venv --without-pip "${venv_dir}"
        fi
    fi

    ensure_venv_pip "${venv_python}"

    if ! "${venv_python}" -V >/dev/null 2>&1; then
        echo "Detected broken virtualenv interpreter at ${venv_python}; recreating .venv" >&2
        rm -rf "${venv_dir}"
        if ! python3 -m venv "${venv_dir}"; then
            python3 -m venv --without-pip "${venv_dir}"
        fi
        ensure_venv_pip "${venv_python}"
    fi

    if [[ "${HOMEAUTO_VENV_AUTO_UPDATE:-0}" == "1" || ! -f "${venv_dir}/.homeauto_bootstrapped" ]]; then
        "${venv_python}" -m pip install --upgrade pip
        "${venv_python}" -m pip install -r requirements.txt
        "${venv_python}" -m pip install -e .
        touch "${venv_dir}/.homeauto_bootstrapped"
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
exec "${PYTHON_BIN}" -m uvicorn audio_service.main:app     --host 0.0.0.0     --port "${AUDIO_SERVICE_PORT}"     --log-level "${AUDIO_LOG_LEVEL:-info}"
EOF
    chmod +x "$audio_start"
  else
    log "Warning: ${audio_start} not found; skipping update"
  fi
}

# Render a systemd unit file and ensure the ExecStart line is always present.
# This helps avoid broken units if a previous installation produced an incomplete
# file (for example, missing ExecStart=).
write_service_unit() {
  local path="$1"
  local description="$2"
  local start_script="$3"

  log "Writing systemd unit to ${path}"
  sudo tee "$path" >/dev/null <<EOF
[Unit]
Description=${description}
After=network.target

[Service]
Type=simple
User=$APP_USER
Environment=APP_HOME=${APP_HOME}
WorkingDirectory=${APP_HOME}
${NETWORK_ENV_BLOCK}ExecStart=${start_script}
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
}

ensure_execstart_present() {
  local path="$1"
  local description="$2"
  local start_script="$3"

  if ! sudo grep -q '^ExecStart=' "$path" 2>/dev/null; then
    log "ExecStart not found in ${path}; rewriting ${description} unit"
    write_service_unit "$path" "$description" "$start_script"
  fi
}

run_cmd() {
  local cmd="$1"
  log "COMMAND: $cmd"
  eval "$cmd"
  local code=$?
  log "EXIT: $code"
  if [ -n "$CURRENT_COMPONENT" ] && [ $code -ne 0 ]; then
    if [ -n "${NON_ZERO_CODES[$CURRENT_COMPONENT]:-}" ]; then
      NON_ZERO_CODES[$CURRENT_COMPONENT]+=",${code}"
    else
      NON_ZERO_CODES[$CURRENT_COMPONENT]="$code"
    fi
  fi
  return $code
}

ask() {
  local prompt="$1 [y/N]: "
  if [ $ASSUME_YES -eq 1 ]; then
    log "Auto-approving prompt: ${prompt% [y/N]: }"
    return 0
  fi
  read -r -p "$prompt" ans
  case "$ans" in
    [yY][eE][sS]|[yY]) return 0 ;;
    *) return 1 ;;
  esac
}

get_env_file_path() {
  if [[ -n "${HOMEAUTO_ENV_FILE:-}" ]]; then
    echo "${HOMEAUTO_ENV_FILE}"
    return
  fi
  local config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
  echo "${config_home}/homeauto/.env"
}

ensure_env_default() {
  local key="$1"
  local default_value="$2"
  local env_file
  env_file="$(get_env_file_path)"

  mkdir -p "$(dirname "${env_file}")"
  touch "${env_file}"

  if grep -q "^${key}=" "${env_file}"; then
    local current
    current=$(grep "^${key}=" "${env_file}" | tail -n1 | cut -d'=' -f2-)
    if [[ -z "${current}" ]]; then
      sed -i "s|^${key}=.*|${key}=${default_value}|" "${env_file}"
      log "Set ${key}=${default_value} in ${env_file}"
    else
      log "Keeping existing ${key} value in ${env_file}"
    fi
  else
    printf '\n%s=%s\n' "${key}" "${default_value}" >> "${env_file}"
    log "Added ${key}=${default_value} to ${env_file}"
  fi
}

ensure_self_signed_cert() {
  local ip=""
  local host=""
  local cert_path="${APP_HOME}/local.crt"
  local key_path="${APP_HOME}/local.key"
  local san_entries=""
  local required_sans=()
  local missing_san=0

  if command -v ip >/dev/null 2>&1; then
    ip=$(ip route get 1 2>/dev/null | awk '{print $7; exit}')
  fi
  if [ -z "$ip" ] && command -v hostname >/dev/null 2>&1; then
    ip=$(hostname -I 2>/dev/null | awk '{print $1}')
  fi
  if [ -z "$ip" ]; then
    ip="127.0.0.1"
  fi

  host=$(hostname -f 2>/dev/null || hostname 2>/dev/null || true)

  required_sans+=("IP:${ip}" "IP:127.0.0.1" "DNS:localhost")
  if [ -n "$host" ]; then
    required_sans+=("DNS:${host}")
  fi

  if [[ -f "$cert_path" && -f "$key_path" ]]; then
    log "Found existing local certificate and key in ${APP_HOME}; validating SAN entries"
    for san in "${required_sans[@]}"; do
      if ! openssl x509 -in "$cert_path" -noout -ext subjectAltName 2>/dev/null | grep -q "$san"; then
        missing_san=1
        log "Existing certificate missing required SAN ${san}; will regenerate"
        break
      fi
    done
    if [ $missing_san -eq 0 ]; then
      return 0
    fi
  fi

  san_entries=$(IFS=, ; echo "${required_sans[*]}")

  log "Generating self-signed TLS certificate for ${ip} in ${APP_HOME}"
  run_cmd "openssl req -x509 -newkey rsa:4096 -sha256 -days 3650 -nodes -keyout ${key_path} -out ${cert_path} -subj \"/CN=${ip}\" -addext \"subjectAltName=${san_entries}\""
}

detect_default_interface() {
  local iface=""
  if command -v ip >/dev/null 2>&1; then
    iface=$(ip route get 8.8.8.8 2>/dev/null | awk '/dev/ {for (i = 1; i <= NF; i++) if ($i == "dev") {print $(i+1); exit}}')
    if [ -z "$iface" ]; then
      iface=$(ip route show default 2>/dev/null | awk '/dev/ {print $5; exit}')
    fi
  fi
  echo "$iface"
}

detect_default_ip() {
  local iface="$1"
  local ip_addr=""
  if command -v ip >/dev/null 2>&1 && [ -n "$iface" ]; then
    ip_addr=$(ip -o -4 addr show "$iface" 2>/dev/null | awk '{split($4,a,"/"); print a[1]; exit}')
  fi
  if [ -z "$ip_addr" ] && command -v hostname >/dev/null 2>&1; then
    ip_addr=$(hostname -I 2>/dev/null | awk '{print $1}')
  fi
  echo "$ip_addr"
}

gather_network_settings() {
  NETWORK_INTERFACE="$CLI_INTERFACE"
  NETWORK_IP="$CLI_IP"

  if [ -z "$NETWORK_INTERFACE" ]; then
    NETWORK_INTERFACE=$(detect_default_interface)
  fi

  if [ -z "$NETWORK_INTERFACE" ]; then
    if [ $ASSUME_YES -eq 0 ]; then
      read -r -p "Enter network interface to record in service configuration (leave blank to skip): " NETWORK_INTERFACE
    else
      log "Could not auto-detect network interface; continuing without setting one."
    fi
  fi

  if [ -z "$NETWORK_IP" ]; then
    NETWORK_IP=$(detect_default_ip "$NETWORK_INTERFACE")
  fi

  if [ -z "$NETWORK_IP" ]; then
    if [ $ASSUME_YES -eq 0 ]; then
      read -r -p "Enter IP address to record in service configuration (leave blank to skip): " NETWORK_IP
    else
      log "Could not auto-detect IP address; continuing without setting one."
    fi
  fi

  if [ -n "$NETWORK_INTERFACE" ]; then
    log "Using network interface: $NETWORK_INTERFACE"
  else
    log "No network interface selected."
  fi

  if [ -n "$NETWORK_IP" ]; then
    log "Using IP address: $NETWORK_IP"
  else
    log "No IP address selected."
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes)
      ASSUME_YES=1
      ;;
    --interface)
      shift
      if [ $# -eq 0 ]; then
        echo "Error: --interface requires a value" >&2
        usage
        exit 1
      fi
      CLI_INTERFACE="$1"
      ;;
    --ip)
      shift
      if [ $# -eq 0 ]; then
        echo "Error: --ip requires a value" >&2
        usage
        exit 1
      fi
      CLI_IP="$1"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
  shift
done

record_status() {
  local component="$1"
  local status="$2"
  local code="$3"
  STATUSES["$component"]="$status"
  CODES["$component"]="$code"
  LOGS["$component"]="$LOG_FILE"
}

write_summary() {
  log "Writing installation summary to install_status.json"
  {
    echo "{";
    local first=1
    for comp in "${!STATUSES[@]}"; do
      if [ $first -eq 0 ]; then echo ","; fi
      local nz="${NON_ZERO_CODES[$comp]:-}"
      printf '  "%s": {"status": "%s", "log": "%s", "code": %s, "non_zero": [%s]}' \
        "$comp" "${STATUSES[$comp]}" "${LOGS[$comp]}" "${CODES[$comp]}" "$nz"
      first=0
    done
    echo; echo "}"
  } > install_status.json
}

trap write_summary EXIT

gather_network_settings

NETWORK_ENV_BLOCK=""
if [ -n "${NETWORK_INTERFACE:-}" ]; then
  NETWORK_ENV_BLOCK+="Environment=NETWORK_INTERFACE=${NETWORK_INTERFACE}\\n"
fi
if [ -n "${NETWORK_IP:-}" ]; then
  NETWORK_ENV_BLOCK+="Environment=NETWORK_IP=${NETWORK_IP}\\n"
fi
NETWORK_ENV_BLOCK=$(printf "%b" "$NETWORK_ENV_BLOCK")
if [ -n "$NETWORK_ENV_BLOCK" ] && [ "${NETWORK_ENV_BLOCK: -1}" != $'\n' ]; then
  NETWORK_ENV_BLOCK+=$'\n'
fi

ensure_app_home_permissions || log "Warning: could not fully repair app directory permissions"

# Create/use local virtual environment and install Python dependencies
if ask "Create or reuse ${APP_HOME}/.venv and install Python dependencies?"; then
  CURRENT_COMPONENT="python_dependencies"
  current_status="installed"
  code=0
  log "Setting up Python virtual environment"
  create_python_venv "${APP_HOME}/.venv"; code=$?
  if [ $code -ne 0 ] && is_debian_like; then
    log "Initial venv creation failed; attempting to install python venv prerequisites and retry"
    ensure_python_venv_prereqs; code=$?
    if [ $code -eq 0 ]; then
      create_python_venv "${APP_HOME}/.venv"; code=$?
    fi
  fi
  [ $code -ne 0 ] && current_status="failed"

  PYTHON_BIN="${APP_HOME}/.venv/bin/python"
  if [ ! -x "$PYTHON_BIN" ]; then
    log "ERROR: expected virtualenv python at ${PYTHON_BIN}"
    current_status="failed"
    code=1
  else
    ensure_venv_pip "$PYTHON_BIN"; code=$?; [ $code -ne 0 ] && current_status="failed"
    PYTHON_BIN="${APP_HOME}/.venv/bin/python"
    if [ "$current_status" != "failed" ]; then
      run_cmd "\"$PYTHON_BIN\" -m pip install --upgrade pip"; code=$?; [ $code -ne 0 ] && current_status="failed"
      run_cmd "\"$PYTHON_BIN\" -m pip install -r requirements.txt"; code=$?; [ $code -ne 0 ] && current_status="failed"
      run_cmd "\"$PYTHON_BIN\" -m pip install -e ."; code=$?; [ $code -ne 0 ] && current_status="failed"
    fi
  fi
  record_status "python_dependencies" "$current_status" $code
else
  log "Skipped Python dependency installation"
  record_status "python_dependencies" "skipped" -1
fi

# Install system packages
if ask "Install system packages?"; then
  CURRENT_COMPONENT="system_packages"
  current_status="installed"
  code=0
  log "Installing system packages"
  run_cmd "sudo apt-get update"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo apt-get install -y python3 python3-pip python3-venv build-essential git curl unzip portaudio19-dev ffmpeg vlc libasound2-dev alsa-utils cargo clang pkg-config libssl-dev cmake nginx openssl"; code=$?; [ $code -ne 0 ] && current_status="failed"
  record_status "system_packages" "$current_status" $code
else
  log "Skipped system package installation"
  record_status "system_packages" "skipped" -1
fi

# Install Arduino CLI + ESP32 core for firmware auto-builds
if ask "Install Arduino CLI and ESP32 core for firmware builds?"; then
  CURRENT_COMPONENT="arduino_cli"
  current_status="installed"
  code=0
  log "Installing Arduino CLI"
  install_arduino_cli; code=$?; [ $code -ne 0 ] && current_status="failed"
  if [ $code -eq 0 ]; then
    run_cmd "arduino-cli core update-index"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "arduino-cli core install esp32:esp32"; code=$?; [ $code -ne 0 ] && current_status="failed"
  fi
  log_arduino_cli_status
  record_status "arduino_cli" "$current_status" $code
else
  log "Skipped Arduino CLI installation"
  log_arduino_cli_status
  record_status "arduino_cli" "skipped" -1
fi

# Configure nginx reverse proxy with self-signed TLS
if ask "Install and configure nginx reverse proxy with local TLS?"; then
  CURRENT_COMPONENT="nginx"
  current_status="installed"
  code=0
  log "Installing nginx"
  run_cmd "sudo apt-get install -y nginx"; code=$?; [ $code -ne 0 ] && current_status="failed"

  ensure_self_signed_cert; code=$?; [ $code -ne 0 ] && current_status="failed"

  SITE_PATH="/etc/nginx/sites-available/homeauto"
  log "COMMAND: sudo tee \"$SITE_PATH\" >/dev/null <<'EOF_NGINX'"
sudo tee "$SITE_PATH" >/dev/null <<EOF_NGINX
# HTTP - Redirect Only
server {
    listen 80;
    server_name _;
    return 301 https://\$host\$request_uri;
}

# HTTPS - Main App
server {
    listen 443 ssl;
    server_name _;

    ssl_certificate ${APP_HOME}/local.crt;
    ssl_certificate_key ${APP_HOME}/local.key;
    ssl_protocols TLSv1.2 TLSv1.3;

    access_log /var/log/nginx/homeauto.access.log;
    error_log /var/log/nginx/homeauto.error.log;

    # 1. Audio WebSocket (Port 5001)
    location /audio/ {
        proxy_pass http://127.0.0.1:5001/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        # Tell the backend the original client connection used HTTPS even though
        # we proxy over plain HTTP locally.
        proxy_set_header X-Forwarded-Proto https;
        proxy_buffering off;
    }

    # 2. Events Stream (Port 5000) - CRITICAL FIX
    location /events {
        proxy_pass http://127.0.0.1:5000/events;

        proxy_buffering off;         # REQUIRED
        chunked_transfer_encoding off; # REQUIRED
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        # Tell the backend the original client connection used HTTPS even though
        # we proxy over plain HTTP locally.
        proxy_set_header X-Forwarded-Proto https;
    }

    # 3. Main App (Port 5000)
    location / {
        proxy_pass http://127.0.0.1:5000;

        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        # Tell the backend the original client connection used HTTPS even though
        # we proxy over plain HTTP locally.
        proxy_set_header X-Forwarded-Proto https;
    }
}
EOF_NGINX
  code=$?
  log "EXIT: $code"
  [ $code -ne 0 ] && current_status="failed"

  run_cmd "sudo ln -sf \"$SITE_PATH\" /etc/nginx/sites-enabled/homeauto"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo rm -f /etc/nginx/sites-enabled/default"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo systemctl enable --now nginx"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo nginx -t"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo systemctl reload nginx"; code=$?; [ $code -ne 0 ] && current_status="failed"

  if [ "$current_status" = "installed" ]; then
    ensure_env_default "AUDIO_BASE_URL" "/audio"
  fi

  record_status "nginx" "$current_status" $code
else
  log "Skipped nginx reverse proxy configuration"
  record_status "nginx" "skipped" -1
fi

# Build Whisper
if ask "Build Whisper (whisper.cpp)?"; then
  CURRENT_COMPONENT="whisper"
  current_status="installed"
  code=0
  log "Building Whisper"
  build_whisper_cpp; code=$?; [ $code -ne 0 ] && current_status="failed"
  if [ "$current_status" = "installed" ] && [ -n "${WHISPER_INSTALLED_BIN}" ]; then
    ensure_env_default "WHISPER_BIN" "${WHISPER_INSTALLED_BIN}"
  fi
  record_status "whisper" "$current_status" $code
else
  log "Skipped Whisper build"
  record_status "whisper" "skipped" -1
fi

# Build Piper
if ask "Build Piper TTS?"; then
  CURRENT_COMPONENT="piper"
  current_status="installed"
  code=0
  log "Building Piper"
  if [ ! -d piper ]; then
    run_cmd "git clone https://github.com/rhasspy/piper.git"; code=$?; [ $code -ne 0 ] && current_status="failed"
  fi
  if [ ! -f piper/Cargo.toml ]; then
    log "Piper clone failed: Cargo.toml not found"
    current_status="failed"
    code=1
  else
    run_cmd "(cd piper && cargo build --release)"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "cp piper/target/release/piper ./piper 2>/dev/null || true"; code=$?; [ $code -ne 0 ] && current_status="failed"
  fi
  record_status "piper" "$current_status" $code
else
  log "Skipped Piper build"
  record_status "piper" "skipped" -1
fi

# Install Vosk model
if ask "Install Vosk model?"; then
  CURRENT_COMPONENT="vosk"
  current_status="installed"
  code=0
  log "Installing Vosk model"
  if [ ! -d /opt/vosk ]; then
    run_cmd "sudo mkdir -p /opt/vosk"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "sudo chown $(id -u):$(id -g) /opt/vosk"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "curl -L -o vosk-model.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "unzip vosk-model.zip -d /opt"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "mv /opt/vosk-model-small-en-us-0.15 /opt/vosk"; code=$?; [ $code -ne 0 ] && current_status="failed"
    run_cmd "rm vosk-model.zip"; code=$?; [ $code -ne 0 ] && current_status="failed"
  fi
  record_status "vosk" "$current_status" $code
else
  log "Skipped Vosk installation"
  record_status "vosk" "skipped" -1
fi

# Node exporter
if ask "Install Prometheus node exporter?"; then
  CURRENT_COMPONENT="node_exporter"
  current_status="installed"
  code=0
  log "Installing node exporter"
  run_cmd "sudo apt-get install -y prometheus-node-exporter"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo systemctl enable --now prometheus-node-exporter"; code=$?; [ $code -ne 0 ] && current_status="failed"
  record_status "node_exporter" "$current_status" $code
else
  log "Skipped node exporter installation"
  record_status "node_exporter" "skipped" -1
fi

# Optional Prometheus scrape configuration
if ask "Create Prometheus scrape config for HomeAuto?"; then
  log "Writing Prometheus scrape config"
  cat <<'EOF3' > prometheus_homeauto.yml
scrape_configs:
  - job_name: 'homeauto'
    static_configs:
      - targets: ['localhost:5000']
        metrics_path: '/metrics'
EOF3
  code=$?
  record_status "prometheus_scrape_config" "created" $code
else
  log "Skipped Prometheus scrape config"
  record_status "prometheus_scrape_config" "skipped" -1
fi

log "Resolving runtime executable for services"
PYTHON_BIN=$(resolve_python_bin)
log "Resolved python at ${PYTHON_BIN}"
if ask "Update start scripts to use ${PYTHON_BIN}?"; then
  rewrite_start_scripts "$PYTHON_BIN"
else
  log "Skipped updating start scripts; existing scripts left unchanged"
fi

# Systemd service
if ask "Create and enable homeauto systemd service?"; then
  CURRENT_COMPONENT="systemd_service"
  current_status="installed"
  code=0
  log "Configuring systemd service"
  SERVICE_PATH="/etc/systemd/system/homeauto.service"
  write_service_unit "$SERVICE_PATH" "HomeAuto Professional Automation Service" "${APP_HOME}/start.sh"
  code=$?
  log "EXIT: $code"
  if [ $code -ne 0 ]; then
    current_status="failed"
    if [ -n "${NON_ZERO_CODES[$CURRENT_COMPONENT]:-}" ]; then
      NON_ZERO_CODES[$CURRENT_COMPONENT]+=",${code}"
    else
      NON_ZERO_CODES[$CURRENT_COMPONENT]="$code"
    fi
  fi
  ensure_execstart_present "$SERVICE_PATH" "HomeAuto" "${APP_HOME}/start.sh"
  run_cmd "sudo systemctl daemon-reload"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo systemctl enable homeauto.service"; code=$?; [ $code -ne 0 ] && current_status="failed"
  record_status "systemd_service" "$current_status" $code
else
  log "Skipped systemd service configuration"
  record_status "systemd_service" "skipped" -1
fi

# Audio service
if ask "Install audio service and enable systemd unit?"; then
  CURRENT_COMPONENT="audio_service"
  current_status="installed"
  code=0
  log "Installing audio service system packages"
  run_cmd "sudo apt-get install -y vlc ffmpeg"; code=$?; [ $code -ne 0 ] && current_status="failed"
  log "Configuring audio service systemd unit"
  SERVICE_PATH="/etc/systemd/system/homeauto-audio.service"
  write_service_unit "$SERVICE_PATH" "HomeAuto Professional Audio Service" "${APP_HOME}/start_audio_service.sh"
  code=$?
  log "EXIT: $code"
  if [ $code -ne 0 ]; then
    current_status="failed"
    if [ -n "${NON_ZERO_CODES[$CURRENT_COMPONENT]:-}" ]; then
      NON_ZERO_CODES[$CURRENT_COMPONENT]+=",${code}"
    else
      NON_ZERO_CODES[$CURRENT_COMPONENT]="$code"
    fi
  fi
  ensure_execstart_present "$SERVICE_PATH" "audio" "${APP_HOME}/start_audio_service.sh"
  run_cmd "sudo systemctl daemon-reload"; code=$?; [ $code -ne 0 ] && current_status="failed"
  run_cmd "sudo systemctl enable --now homeauto-audio.service"; code=$?; [ $code -ne 0 ] && current_status="failed"
  record_status "audio_service" "$current_status" $code
else
  log "Skipped audio service installation"
  record_status "audio_service" "skipped" -1
fi

log "Installation script complete"
