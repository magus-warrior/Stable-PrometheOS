#!/usr/bin/env bash
set -euo pipefail

# Guided ESP32 build/flash/provision for HomeAuto PrometheOS repo
# - CLI-only (arduino-cli + esptool)
# - Works around Arduino sketch folder naming rules
# - Can send WIFI creds + PINSCHEMA over serial (no screen typing)

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FW_DIR="${REPO_ROOT}/hardware/firmware/esp32"
DEFAULT_PORT="/dev/ttyUSB0"
DEFAULT_FQBN="${HOMEAUTO_ESP32_FQBN:-esp32:esp32:esp32}"

say() { printf "\n%s\n" "$*"; }
die() { printf "\nERROR: %s\n" "$*" >&2; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "Missing command: $1"; }

discover_serial_ports() {
  local -a found=()
  local patterns=(
    "/dev/ttyUSB*"
    "/dev/ttyACM*"
    "/dev/cu.usb*"
    "/dev/cu.SLAB*"
    "/dev/cu.wchusb*"
  )

  for pattern in "${patterns[@]}"; do
    for candidate in $pattern; do
      [[ -e "$candidate" ]] || continue
      found+=("$candidate")
    done
  done

  if command -v printf >/dev/null 2>&1; then
    printf '%s\n' "${found[@]}" | awk 'NF' | sort -u
  else
    printf '%s\n' "${found[@]}"
  fi
}

select_serial_port() {
  mapfile -t detected_ports < <(discover_serial_ports)
  if [[ ${#detected_ports[@]} -eq 0 ]]; then
    prompt PORT "Serial port" "$DEFAULT_PORT"
    return
  fi

  if [[ ${#detected_ports[@]} -eq 1 ]]; then
    PORT="${detected_ports[0]}"
    say "Detected serial port: ${PORT}"
    return
  fi

  say "Detected multiple serial ports:"
  local i=1
  for p in "${detected_ports[@]}"; do
    printf '  %d) %s\n' "$i" "$p"
    ((i++))
  done
  prompt PORT_CHOICE "Choose port number (or type full path)" "1"
  if [[ "$PORT_CHOICE" =~ ^[0-9]+$ ]] && (( PORT_CHOICE >= 1 && PORT_CHOICE <= ${#detected_ports[@]} )); then
    PORT="${detected_ports[PORT_CHOICE-1]}"
  else
    PORT="$PORT_CHOICE"
  fi
}

has_esp32_core() {
  arduino-cli core list 2>/dev/null | awk '{print $1}' | grep -Fxq "esp32:esp32"
}

has_arduinojson_lib() {
  arduino-cli lib list 2>/dev/null | awk '{print $1}' | grep -Fxq "ArduinoJson"
}

verify_action_commands() {
  local do_compile="$1"
  local do_flash="$2"
  local do_prov="$3"

  if [[ "${do_compile,,}" != "n" ]]; then
    need_cmd arduino-cli
    has_esp32_core || die "Missing Arduino core esp32:esp32. Re-run and choose prerequisite install/update checks."
    has_arduinojson_lib || die "Missing Arduino library ArduinoJson. Re-run and choose prerequisite install/update checks."
  fi

  if [[ "${do_flash,,}" == "y" ]]; then
    need_cmd esptool
  fi

  if [[ "${do_prov,,}" == "y" ]]; then
    need_cmd stty
    need_cmd timeout
  fi
}

port_in_use_by() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof "$port" 2>/dev/null || true
  else
    echo "(lsof not installed)"
  fi
}

kill_port_hogs() {
  local port="$1"
  say "Attempting to stop common port hogs (screen/esptool)..."
  pkill -f "screen ${port}" 2>/dev/null || true
  pkill -f "esptool" 2>/dev/null || true
}

prompt() {
  local var="$1"
  local msg="$2"
  local default="${3:-}"
  local secret="${4:-0}"

  if [[ "$secret" == "1" ]]; then
    read -r -s -p "${msg}${default:+ [default: ${default}]}: " "$var"
    echo
  else
    read -r -p "${msg}${default:+ [default: ${default}]}: " "$var"
  fi

  if [[ -z "${!var}" && -n "$default" ]]; then
    printf -v "$var" "%s" "$default"
  fi
}

install_or_update_prereqs() {
  say "Prereqs check:"
  need_cmd arduino-cli
  need_cmd esptool

  say "Ensuring ESP32 core + ArduinoJson exist (may take a minute the first time)..."
  arduino-cli core update-index >/dev/null
  if has_esp32_core; then
    say "ESP32 core already installed."
  else
    arduino-cli core install esp32:esp32 >/dev/null
  fi

  arduino-cli lib update-index >/dev/null
  if has_arduinojson_lib; then
    say "ArduinoJson already installed."
  else
    arduino-cli lib install ArduinoJson >/dev/null
  fi
}

make_temp_sketch_dir() {
  local mode="$1"  # wifi or usb
  local ino_src="${FW_DIR}/firmware_${mode}_mode.ino"
  [[ -f "$ino_src" ]] || die "Missing sketch: $ino_src"

  local sk_dir="/tmp/firmware_${mode}_mode"
  rm -rf "$sk_dir"
  mkdir -p "$sk_dir"

  # Arduino CLI expects <folder>/<folder>.ino
  cp "$ino_src" "${sk_dir}/firmware_${mode}_mode.ino"
  echo "$sk_dir"
}

compile_mode() {
  local mode="$1"
  local fqbn="$2"

  say "Compiling ${mode} firmware with arduino-cli (FQBN=${fqbn})..."
  local out_dir="/tmp/esp32_${mode}_build"
  rm -rf "$out_dir"
  mkdir -p "$out_dir"

  local sk_dir
  sk_dir="$(make_temp_sketch_dir "$mode")"

  arduino-cli compile --fqbn "$fqbn" --output-dir "$out_dir" "$sk_dir"

  # Pick the .bin that matches the sketch name if present; else first .bin.
  local preferred="${out_dir}/firmware_${mode}_mode.ino.bin"
  local bin=""
  if [[ -f "$preferred" ]]; then
    bin="$preferred"
  else
    bin="$(ls -1 "$out_dir"/*.bin 2>/dev/null | head -n 1 || true)"
  fi
  [[ -n "$bin" && -f "$bin" ]] || die "Compile succeeded but no .bin found in $out_dir"

  local dest="${FW_DIR}/firmware_${mode}_mode.bin"
  cp -f "$bin" "$dest"
  say "Built: $dest"
  ls -lh "$dest"
}

ensure_port_free_or_die() {
  local port="$1"
  local info
  info="$(port_in_use_by "$port" || true)"
  if [[ -n "$info" ]]; then
    say "Port appears busy: $port"
    echo "$info"
    prompt KILL "Kill common hogs (screen/esptool) now? (y/N)" "N"
    if [[ "${KILL,,}" == "y" ]]; then
      kill_port_hogs "$port"
      sleep 1
      info="$(port_in_use_by "$port" || true)"
      if [[ -n "$info" ]]; then
        say "Still busy:"
        echo "$info"
        die "Port is still in use. Close/kill the owning process, then re-run."
      fi
    else
      die "Port is busy. Close the owning process and re-run."
    fi
  fi
}

flash_bin() {
  local port="$1"
  local mode="$2"
  local bin="${FW_DIR}/firmware_${mode}_mode.bin"
  [[ -f "$bin" ]] || die "Missing bin: $bin (compile first)"

  ensure_port_free_or_die "$port"

  say "Flashing $bin to $port at 0x10000 (app-only)..."
  say "If it fails to connect: hold BOOT, tap EN, release BOOT when it starts."
  esptool --port "$port" --baud 460800 write-flash 0x10000 "$bin"
  say "Flash complete."
}

serial_send() {
  local port="$1"
  local line="$2"
  # configure serial and write line
  stty -F "$port" 115200 raw -echo -icanon -crtscts
  printf "%s\n" "$line" > "$port"
}

provision_over_serial() {
  local port="$1"
  ensure_port_free_or_die "$port"

  say "Provisioning over serial (115200)."
  prompt SSID "WiFi SSID"
  prompt PASS "WiFi password" "" 1
  prompt ENDPOINT_MODE "PrometheOS endpoint mode: 1) nginx + TLS (recommended)  2) direct app port" "1"
  prompt HOST_IP "PrometheOS host/IP (no scheme/path)" "192.168.7.190"
  local suggested_host="https://${HOST_IP}"
  if [[ "$ENDPOINT_MODE" == "2" ]]; then
    suggested_host="http://${HOST_IP}:5000"
  fi
  prompt HOST "PrometheOS base URL (e.g. https://192.168.7.190 or http://192.168.7.190:5000)" "$suggested_host"
  while [[ ! "$HOST" =~ ^https?:// ]]; do
    say "Invalid HOST value. It must start with http:// or https:// (for example: https://192.168.7.190 or http://192.168.7.190:5000)."
    prompt HOST "PrometheOS base URL (e.g. https://192.168.7.190 or http://192.168.7.190:5000)" "$suggested_host"
  done
  if [[ "$HOST" == https://* && "$HOST" == *:5000* ]]; then
    say "Warning: HTTPS typically fronts nginx on port 443. Direct app port is usually http://...:5000"
  fi
  if command -v curl >/dev/null 2>&1; then
    local probe_url="${HOST%/}/api/esp32/register"
    local probe_http_code=""
    probe_http_code="$(curl -sS -m 4 -o /dev/null -w '%{http_code}' -X POST "$probe_url" -H 'Content-Type: application/json' -d '{}' 2>/dev/null || true)"
    case "$probe_http_code" in
      200|201|202|204)
        ;;
      400|401|403|404|409|422)
        say "Probe reached ${probe_url} (HTTP ${probe_http_code}). This is expected without full registration payload."
        ;;
      405)
        say "Warning: ${probe_url} returned HTTP 405 Method Not Allowed. This usually means a reverse-proxy/path rule is blocking POST on /api/esp32/register."
        ;;
      000|"")
        say "Warning: could not reach ${probe_url}. Double-check the host/IP and whether HomeAuto is reachable from your ESP32 network."
        ;;
      *)
        say "Warning: ${probe_url} returned HTTP ${probe_http_code}. Check reverse-proxy routing and HomeAuto logs for /api/esp32/register."
        ;;
    esac
  fi
  prompt NAME "Device name" "esp32node"

  # Suggest unique token from MAC if possible.
  local mac=""
  if command -v esptool >/dev/null 2>&1; then
    mac="$(esptool --port "$port" chip-id 2>/dev/null | awk '/MAC:/{print $2}' | tail -n1 || true)"
  fi
  local default_token="esp32node"
  if [[ -n "$mac" ]]; then
    default_token="esp32-${mac//:/-}"
  fi
  prompt TOKEN "Token (match what PrometheOS expects; unique per device recommended)" "$default_token"

  prompt PINJSON "PIN schema JSON (one line)" '{"pins":[]}'

  say "Registration target: ${HOST}/api/esp32/register"

  say "Sending WIFI creds..."
  serial_send "$port" "WIFI_SSID:${SSID},WIFI_PASS:${PASS},TOKEN:${TOKEN},HOST:${HOST},NAME:${NAME}"
  sleep 0.2
  say "Sending PINSCHEMA..."
  serial_send "$port" "PINSCHEMA:${PINJSON}"

  say "Waiting up to 8s for response..."
  timeout 8 cat "$port" || true
  say "If you saw 'OK' and then a reboot banner, provisioning was accepted."
}

main() {
  cd "$REPO_ROOT"

  say "ESP32 Guided Setup (HomeAuto/PrometheOS)"
  select_serial_port
  prompt FQBN "Arduino FQBN" "$DEFAULT_FQBN"
  prompt MODE "Mode to build (wifi or usb)" "wifi"
  prompt DO_COMPILE "Compile ${MODE} firmware now? (Y/n)" "Y"
  prompt DO_FLASH "Flash compiled ${MODE} bin to device? (y/N)" "N"
  prompt DO_PROV "Send WiFi + PIN schema over serial now? (y/N)" "N"
  prompt RUN_PREREQ_INSTALL "Run prerequisite install/update checks now? (y/N)" "N"

  [[ "$MODE" == "wifi" || "$MODE" == "usb" ]] || die "Mode must be wifi or usb"

  if [[ "${RUN_PREREQ_INSTALL,,}" == "y" ]]; then
    install_or_update_prereqs
  else
    verify_action_commands "$DO_COMPILE" "$DO_FLASH" "$DO_PROV"
  fi

  if [[ "${DO_COMPILE,,}" != "n" ]]; then
    compile_mode "$MODE" "$FQBN"
  fi

  if [[ "${DO_FLASH,,}" == "y" ]]; then
    flash_bin "$PORT" "$MODE"
  fi

  if [[ "${DO_PROV,,}" == "y" ]]; then
    provision_over_serial "$PORT"
  fi

  say "Done."
}

main "$@"
