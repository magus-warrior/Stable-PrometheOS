import os
import subprocess
import time
import re
import json
import sys
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
import shutil
import tempfile
import signal
from typing import Iterable
import urllib.error
import logging
import fcntl
import threading

from .settings import DEFAULT_FLASH_ADDRESS, load_esp_config

try:  # pragma: no cover - optional dependency
    from serial.tools import list_ports  # type: ignore
    import serial  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    list_ports = None  # type: ignore
    serial = None  # type: ignore

try:  # pragma: no cover - optional dependency
    import psutil  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    psutil = None  # type: ignore


def resolve_esptool_command() -> list[str]:
    """Return the command prefix for invoking *esptool*.

    Prefer the ``esptool.py`` executable when available, otherwise fall back to
    ``python -m esptool`` after ensuring the module can be imported.
    """

    attempted: list[str] = []

    cfg = load_esp_config()

    env_override = cfg.esptool_path
    if env_override:
        attempted.append(env_override)
        env_path = Path(env_override)
        if env_path.is_file():
            return [str(env_path)]

        env_resolved = shutil.which(env_override)
        if env_resolved:
            return [env_resolved]

    for exe in ('esptool.py', 'esptool'):
        attempted.append(exe)
        esptool_path = shutil.which(exe)
        if esptool_path:
            return [esptool_path]

    try:  # pragma: no cover - optional dependency
        import esptool  # type: ignore  # noqa: F401
    except Exception as e:  # pragma: no cover - optional dependency
        path_info = os.environ.get('PATH', '')
        attempts = ', '.join(attempted) if attempted else 'none'
        raise RuntimeError(
            'esptool is required to flash ESP32 devices. '
            f"PATH={path_info!r}. Attempted executables: {attempts}"
        ) from e

    return [sys.executable, '-m', 'esptool']


from . import firmware as firmware_utils

log = logging.getLogger(__name__)

FLASH_LOCK_PATH = Path(tempfile.gettempdir()) / "homeauto_esp32_flash.lock"
FLASH_DIAGNOSTIC_LIMIT = 200
FLASH_DIAGNOSTICS: deque[dict[str, object]] = deque(maxlen=FLASH_DIAGNOSTIC_LIMIT)
FLASH_DIAGNOSTICS_LOCK = threading.Lock()


def _timestamp_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def start_flash_attempt(serial_port: str) -> str:
    return f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"


def record_flash_diagnostic(
    attempt_id: str,
    serial_port: str,
    stage: str,
    success: bool,
    error: str | None = None,
    error_code: str | None = None,
    suggested_action: str | None = None,
    stdout: str | None = None,
    stderr: str | None = None,
    timestamp: str | None = None,
    update_existing: bool = True,
) -> dict[str, object]:
    """Append or update a diagnostic entry for a flash/provision stage."""

    record: dict[str, object] = {
        "attempt_id": attempt_id,
        "timestamp": timestamp or _timestamp_iso(),
        "serial_port": serial_port,
        "stage": stage,
        "success": success,
        "error": error,
    }
    if error_code:
        record["error_code"] = error_code
    if suggested_action:
        record["suggested_action"] = suggested_action
    if stdout is not None:
        record["stdout"] = stdout
    if stderr is not None:
        record["stderr"] = stderr

    with FLASH_DIAGNOSTICS_LOCK:
        if update_existing:
            for existing in reversed(FLASH_DIAGNOSTICS):
                if (
                    existing.get("attempt_id") == attempt_id
                    and existing.get("stage") == stage
                ):
                    existing.update(record)
                    return existing
        FLASH_DIAGNOSTICS.append(record)
    return record


class FirmwarePreflightError(RuntimeError):
    """Structured firmware preflight errors for UI consumption."""

    def __init__(
        self,
        error_code: str,
        details: str,
        suggested_action: str | None = None,
    ) -> None:
        super().__init__(details)
        self.error_code = error_code
        self.details = details
        self.suggested_action = suggested_action

    def as_dict(self) -> dict[str, str]:
        payload = {
            "error": "firmware_preflight",
            "error_code": self.error_code,
            "details": self.details,
        }
        if self.suggested_action:
            payload["suggested_action"] = self.suggested_action
        return payload


def _validate_firmware_image(path: Path, label: str) -> None:
    """Ensure the firmware image at ``path`` looks like an ESP32 binary."""

    try:
        size = path.stat().st_size
        header = path.read_bytes()[:16]
    except FileNotFoundError as exc:  # pragma: no cover - defensive
        raise RuntimeError(
            f'{label} firmware image missing ({path})'
        ) from exc

    if size < 4:
        raise RuntimeError(
            f'{label} firmware image is too small ({size} bytes at {path})'
        )

    if header.startswith(b'binary stub'):
        raise RuntimeError(
            f'{label} firmware image invalid (placeholder file detected at {path})'
        )

    if firmware_utils.is_truncated(path):
        raise RuntimeError(
            f'{label} firmware image appears truncated ({size} bytes at {path})'
        )

    if len(header) < 4:
        raise RuntimeError(
            f'{label} firmware image is too small ({path})'
        )

    magic = header[0]
    if magic != 0xE9:  # expected ESP32 app image magic
        if header.startswith(b'binary stub'):
            detail = (
                'placeholder file detected; install the bundled firmware '
                'images from the HomeAuto release archive'
            )
        else:
            detail = f'unexpected magic 0x{magic:02x}'
        raise RuntimeError(
            f'{label} firmware image invalid ({detail} at {path})'
        )


def _ensure_firmware_directory(directory: Path) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except Exception as exc:  # pragma: no cover - defensive
        raise FirmwarePreflightError(
            error_code="directory",
            details=f"Unable to create firmware directory at {directory}",
        ) from exc

    test_path = directory / ".write_test"
    try:
        test_path.write_text("ok")
        test_path.unlink()
    except Exception as exc:  # pragma: no cover - defensive
        raise FirmwarePreflightError(
            error_code="directory",
            details=f"Firmware directory is not writable ({directory})",
            suggested_action="Check filesystem permissions for the firmware directory.",
        ) from exc


def _select_firmware_generation_method() -> str:
    base_url = os.environ.get("HOMEAUTO_FIRMWARE_BASE_URL") or (
        firmware_utils.DEFAULT_FIRMWARE_BASE_URL
    )
    if base_url:
        return "download"
    bundled = set(firmware_utils.firmware_bundle.bundled_modes())
    if {"usb", "wifi"}.issubset(bundled):
        return "bundled payload"
    return "build"


def _classify_firmware_error(exc: RuntimeError) -> str:
    message = str(exc).lower()
    if "arduino-cli" in message and ("install" in message or "missing" in message):
        return "missing_toolchain"
    if "compile" in message or "build" in message:
        return "build"
    return "build"


def _preflight_firmware_images() -> tuple[Path, Path]:
    firmware_dir = firmware_utils.firmware_directory()
    _ensure_firmware_directory(firmware_dir)

    method = _select_firmware_generation_method()
    log.info("ESP32 firmware generation method: %s", method)

    usb_bin = firmware_utils.firmware_path("usb", firmware_dir)
    wifi_bin = firmware_utils.firmware_path("wifi", firmware_dir)

    def needs_generation() -> bool:
        try:
            _validate_firmware_image(usb_bin, "USB provisioning")
            _validate_firmware_image(wifi_bin, "Wi-Fi runtime")
            return False
        except RuntimeError:
            return True

    if needs_generation():
        try:
            firmware_utils.ensure_firmware_images(directory=firmware_dir)
        except urllib.error.URLError as exc:
            suggested_action = (
                "Check network access or set HOMEAUTO_FIRMWARE_BASE_URL to a "
                "mirror that hosts firmware_usb_mode.bin and firmware_wifi_mode.bin."
            )
            detail = getattr(exc, "reason", None) or str(exc)
            details = (
                "Unable to download ESP32 firmware images automatically "
                f"({detail})."
            )
            raise FirmwarePreflightError(
                error_code="download",
                details=details,
                suggested_action=suggested_action,
            ) from exc
        except RuntimeError as exc:
            step = _classify_firmware_error(exc)
            raise FirmwarePreflightError(
                error_code=step,
                details=str(exc),
            ) from exc

        try:
            _validate_firmware_image(usb_bin, "USB provisioning")
            _validate_firmware_image(wifi_bin, "Wi-Fi runtime")
        except RuntimeError as exc:
            raise FirmwarePreflightError(
                error_code="validation",
                details=str(exc),
            ) from exc

    return usb_bin, wifi_bin


def firmware_status() -> dict:
    firmware_dir = firmware_utils.firmware_directory()
    status: dict[str, object] = {
        "directory": str(firmware_dir),
        "method": _select_firmware_generation_method(),
        "ready": True,
        "images": {},
    }
    images: dict[str, dict[str, object]] = {}
    for mode, label in (("usb", "USB provisioning"), ("wifi", "Wi-Fi runtime")):
        path = firmware_utils.firmware_path(mode, firmware_dir)
        info: dict[str, object] = {
            "path": str(path),
            "exists": path.exists(),
        }
        if path.exists():
            size = path.stat().st_size
            info["size"] = size
            info["placeholder"] = firmware_utils.is_placeholder(path)
            info["truncated"] = firmware_utils.is_truncated(path)
            try:
                _validate_firmware_image(path, label)
                info["valid"] = True
            except RuntimeError as exc:
                info["valid"] = False
                info["error"] = str(exc)
                status["ready"] = False
        else:
            info["valid"] = False
            info["error"] = "missing"
            status["ready"] = False
        images[mode] = info
    status["images"] = images
    status["recover"] = firmware_utils.recover_manifest(firmware_dir)
    return status


def classify_flash_error(error: str | None) -> tuple[str | None, str | None]:
    if not error:
        return None, None
    lowered = error.lower()
    if "stuck in bootloader" in lowered:
        return (
            "bootloader_stuck",
            "Hold the BOOT button while resetting, or check GPIO0 so the ESP32 "
            "can exit the bootloader.",
        )
    if (
        "invalid header" in lowered
        or "flash header" in lowered
        or "flash appears empty" in lowered
    ):
        return (
            "invalid_flash_header",
            "Flash contents appear invalid/blank. Run Recover / Factory Restore to flash bootloader, partitions, and app.",
        )
    if "no response" in lowered or "timed out" in lowered:
        return (
            None,
            "Confirm the ESP32 is powered, in provisioning mode, and the correct "
            "serial port is selected."
        )
    if "bootloader" in lowered:
        return (
            None,
            "Hold the BOOT button or check GPIO0 to keep the ESP32 out of the bootloader.",
        )
    if "permission denied" in lowered:
        return None, "Check that the process has permission to access the serial port."
    return None, None


def _derive_suggested_action(error: str | None) -> str | None:
    _, suggested_action = classify_flash_error(error)
    return suggested_action


def get_flash_diagnostics() -> dict[str, object]:
    with FLASH_DIAGNOSTICS_LOCK:
        attempts = list(FLASH_DIAGNOSTICS)
    latest = attempts[-1] if attempts else None
    return {"attempts": attempts, "latest": latest}


def _format_process_error(exc: subprocess.CalledProcessError) -> str:
    """Return a user friendly message for a failed *esptool* invocation."""

    cmd: Iterable[str]
    if isinstance(exc.cmd, (list, tuple)):
        cmd = [str(part) for part in exc.cmd]
    else:
        cmd = [str(exc.cmd)]

    summary = f"{' '.join(cmd)} exited with status {exc.returncode}"

    stderr = (exc.stderr or '').strip()
    stdout = (exc.stdout or '').strip()
    details = stderr or stdout
    if details:
        summary = f"{summary}: {details}"
    else:
        summary = f"{summary}."

    hint = ''
    lowered = details.lower()
    if 'failed to connect' in lowered:
        hint = (
            ' Ensure the ESP32 is connected, in bootloader mode, '
            'and that the correct serial port is selected.'
        )
    elif 'permission denied' in lowered:
        hint = ' Check that the process has permission to access the serial port.'

    return f"{summary}{hint}"


def _get_port_owner(port: str) -> dict | None:
    """Return information about processes holding the serial device."""

    processes: list[dict[str, object]] = []

    if psutil is not None:
        for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'open_files']):
            try:
                open_files = proc.info.get('open_files') or []
                if any(f.path == port for f in open_files):
                    processes.append({
                        "pid": proc.info["pid"],
                        "name": proc.info.get("name"),
                        "cmdline": proc.info.get("cmdline") or [],
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

    if not processes:
        try:
            output = subprocess.check_output(
                ["fuser", port],
                stderr=subprocess.STDOUT,
                text=True,
            ).strip()
        except (FileNotFoundError, subprocess.CalledProcessError):
            output = ""
        if output:
            pids = [int(pid) for pid in re.findall(r"\d+", output)]
            for pid in pids:
                info: dict[str, object] = {"pid": pid}
                if psutil is not None:
                    try:
                        proc = psutil.Process(pid)
                        info["name"] = proc.name()
                        cmdline = proc.cmdline()
                        if cmdline:
                            info["cmdline"] = cmdline
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                processes.append(info)

    if not processes:
        return None

    current_pid = os.getpid()
    filtered_processes: list[dict[str, object]] = []
    for process in processes:
        if not isinstance(process, dict):
            continue
        pid = process.get("pid")
        if isinstance(pid, int):
            if pid <= 0:
                continue
            if pid == current_pid:
                continue
        filtered_processes.append(process)

    if not filtered_processes:
        return None

    return {"processes": filtered_processes}


def _format_process_list(processes: list[dict[str, object]] | None) -> str:
    if not processes:
        return ""
    entries = []
    for proc in processes:
        if not isinstance(proc, dict):
            continue
        pid = proc.get("pid")
        name = proc.get("name") or "process"
        if pid is not None:
            entries.append(f"{name} (pid {pid})")
    return ", ".join(entries)


def _terminate_port_owners(port_owner: dict | None) -> list[int]:
    if not port_owner:
        return []
    processes = port_owner.get("processes")
    if not isinstance(processes, list):
        return []
    pids = [proc.get("pid") for proc in processes if isinstance(proc, dict)]
    pid_list = [pid for pid in pids if isinstance(pid, int)]
    if not pid_list:
        return []

    terminated: list[int] = []
    if psutil is not None:
        proc_objs = []
        for pid in pid_list:
            try:
                proc = psutil.Process(pid)
                proc.terminate()
                proc_objs.append(proc)
                terminated.append(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if proc_objs:
            gone, alive = psutil.wait_procs(proc_objs, timeout=3)
            if alive:
                for proc in alive:
                    try:
                        proc.kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
                psutil.wait_procs(alive, timeout=3)
    else:
        for pid in pid_list:
            try:
                os.kill(pid, signal.SIGTERM)
                terminated.append(pid)
            except ProcessLookupError:
                continue
            except PermissionError:
                continue
        time.sleep(0.5)
        for pid in list(terminated):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                continue
            except PermissionError:
                continue
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                continue
            except PermissionError:
                continue
    return terminated


def _attempt_esptool_run(esptool_cmd: list[str], serial_port: str) -> None:
    """Try to exit the bootloader and run the flashed application."""

    run_cmd = [*esptool_cmd, '--port', serial_port, 'run']
    try:
        subprocess.run(run_cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:  # pragma: no cover - depends on tool version
        log.info("ESP32 run command failed: %s", _format_process_error(exc))


def _read_flash_header(
    esptool_cmd: list[str],
    serial_port: str,
    address: str,
) -> bytes | None:
    """Read the first 4 bytes at *address* using esptool."""

    with tempfile.NamedTemporaryFile(delete=False) as tmp_file:
        tmp_path = Path(tmp_file.name)

    cmd = [*esptool_cmd, '--port', serial_port, 'read_flash', address, '4', str(tmp_path)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:  # pragma: no cover - best effort
        log.info("ESP32 flash header read failed: %s", _format_process_error(exc))
        tmp_path.unlink(missing_ok=True)
        return None

    try:
        data = tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)

    return data[:4] if data else None




def _run_esptool_command(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def _preflight_chip_id(esptool_cmd: list[str], serial_port: str) -> None:
    cmd = [*esptool_cmd, '--port', serial_port, 'chip_id']
    try:
        result = _run_esptool_command(cmd)
    except subprocess.CalledProcessError as exc:
        raise FirmwarePreflightError(
            error_code='chip_id',
            details='Unable to query ESP32 chip ID on the selected serial port.',
            suggested_action='Confirm the port, cable, and board power then retry.',
        ) from exc
    stdout = result.stdout or ''
    stderr = result.stderr or ''
    output = (stdout + "\n" + stderr).lower()
    supported = ('esp32', 'esp32-s2', 'esp32-s3', 'esp32-c3', 'esp32-c6')
    if not any(chip in output for chip in supported):
        raise FirmwarePreflightError(
            error_code='unsupported_chip',
            details='Connected chip is not in the supported ESP32 family list.',
            suggested_action='Use Recover/Factory Restore only on supported ESP32 boards.',
        )


def _preflight_app_region(esptool_cmd: list[str], serial_port: str, flash_address: str) -> None:
    header = _read_flash_header(esptool_cmd, serial_port, flash_address)
    if header == b'\xff\xff\xff\xff':
        raise FirmwarePreflightError(
            error_code='blank_flash',
            details=(
                f'Application region at {flash_address} is blank (0xFFFFFFFF). '
                'Use Recover / Factory Restore to flash bootloader, partitions, and app image.'
            ),
            suggested_action='Run Recover / Factory Restore from the ESP32 section.',
        )
def _notify_flash_failure(name: str, message: str) -> None:
    """Remove the interface entry and emit a scheduler event."""

    try:
        from homeauto.core import INTERFACES, CFG_LOCK, scheduler

        with CFG_LOCK:
            INTERFACES.pop(name, None)
        scheduler.queue_event({
            'event': 'flash_failed',
            'data': {'name': name, 'error': message, 'retry': True},
        })
    except Exception:  # pragma: no cover - best effort cleanup
        pass


def _invalid_header_runtime_error(
    esptool_cmd: list[str],
    serial_port: str,
    flash_address: str,
    detail: str,
) -> RuntimeError:
    """Build a consistent runtime error for invalid firmware headers."""

    header = _read_flash_header(esptool_cmd, serial_port, flash_address)
    if header:
        header_hex = header.hex()
        message = (
            'Provisioning firmware did not boot '
            f'(flash header 0x{header_hex} at {flash_address}; '
            f'device reported "{detail}"). '
            'Ensure the firmware is flashed at the correct address '
            'and avoid erase_flash so the bootloader remains intact.'
        )
        if header == b'\xff\xff\xff\xff':
            message = (
                'Provisioning firmware did not boot '
                f'(flash appears empty at {flash_address}; '
                f'header 0x{header_hex}). '
                'Ensure the firmware is flashed at the correct address '
                'and avoid erase_flash so the bootloader remains intact.'
            )
        return RuntimeError(message)
    return RuntimeError(
        'Provisioning firmware did not boot '
        f'({detail}). Ensure the firmware is flashed at '
        f'{flash_address} and avoid erase_flash so the bootloader '
        'remains intact.'
    )


def _open_serial_with_retry(
    serial_port: str,
    baudrate: int,
    timeout: float,
    attempts: int = 6,
    delay: float = 0.5,
) -> "serial.Serial":
    """Open a serial connection with retries to survive ESP32 resets."""

    if serial is None:  # pragma: no cover - defensive
        raise RuntimeError('PySerial is required to provision Wi-Fi credentials')

    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return serial.Serial(serial_port, baudrate, timeout=timeout)
        except Exception as exc:  # pragma: no cover - depends on device state
            last_exc = exc
            log.info(
                "ESP32 serial port not ready (attempt %s/%s): %s",
                attempt,
                attempts,
                exc,
            )
            time.sleep(delay)
    message = (
        f'Unable to open serial port {serial_port} after flashing. '
        'Ensure no other application is using the port and reconnect the device.'
    )
    raise RuntimeError(message) from last_exc


def _toggle_serial_control_lines(
    serial_port: str,
    baudrate: int = 115200,
    delay: float = 0.1,
) -> None:
    """Toggle DTR/RTS to exit bootloader into the USB provisioning firmware."""

    if serial is None:  # pragma: no cover - defensive
        raise RuntimeError('PySerial is required to toggle serial control lines')

    try:
        with serial.Serial(serial_port, baudrate, timeout=0.5) as ser:
            ser.dtr = False
            ser.rts = True
            time.sleep(delay)
            ser.dtr = True
            ser.rts = False
            time.sleep(delay)
    except Exception as exc:  # pragma: no cover - best effort
        log.info("ESP32 serial control toggle failed for %s: %s", serial_port, exc)


def _probe_serial_port(
    serial_port: str,
    baudrate: int,
    timeout: float = 0.5,
) -> bool:
    """Open a serial port briefly and optionally read a short line."""

    if serial is None:  # pragma: no cover - defensive
        raise RuntimeError('PySerial is required to probe serial ports')

    try:
        with serial.Serial(serial_port, baudrate, timeout=timeout) as ser:
            try:
                ser.reset_input_buffer()
            except Exception:
                pass
            try:
                ser.write(b'\n')
                ser.flush()
                ser.readline()
            except Exception:
                log.info(
                    "ESP32 serial probe read failed for %s at %s baud",
                    serial_port,
                    baudrate,
                )
            return True
    except Exception as exc:
        log.info(
            "ESP32 serial probe open failed for %s at %s baud: %s",
            serial_port,
            baudrate,
            exc,
        )
        return False


def _preflight_serial_connection(serial_port: str) -> None:
    """Ensure the serial port responds at common baud rates."""

    if serial is None:  # pragma: no cover - defensive
        raise FirmwarePreflightError(
            error_code="serial_port",
            details="PySerial is required to preflight serial connections.",
            suggested_action="Install pyserial to continue flashing/provisioning.",
        )

    for baudrate in (115200, 921600):
        if _probe_serial_port(serial_port, baudrate):
            return

    raise FirmwarePreflightError(
        error_code="serial_port",
        details=(
            "Hardware/cable/connection issue: unable to open serial port "
            f"{serial_port} at 115200 or 921600 baud."
        ),
        suggested_action="Check the USB cable, power, and serial drivers before retrying.",
    )


def audit_serial_port(serial_port: str, force_claim: bool = False) -> None:
    """Audit the serial port and optionally force-claim ownership."""

    port_owner = _get_port_owner(serial_port)
    if not port_owner:
        return

    processes = port_owner.get("processes") if isinstance(port_owner, dict) else None
    detail = _format_process_list(processes if isinstance(processes, list) else None)
    if force_claim:
        terminated = _terminate_port_owners(port_owner)
        if terminated:
            time.sleep(0.5)
            port_owner = _get_port_owner(serial_port)
        if port_owner:
            processes = port_owner.get("processes") if isinstance(port_owner, dict) else None
            detail = _format_process_list(processes if isinstance(processes, list) else None)
            message = f"Serial port {serial_port} is still in use after force claim."
            if detail:
                message = f"{message} Detected: {detail}."
            raise FirmwarePreflightError(
                error_code="serial_port",
                details=message,
                suggested_action=(
                    "Disconnect the device or close the remaining process and retry."
                ),
            )
    else:
        message = f"Serial port {serial_port} is currently in use."
        if detail:
            message = f"{message} Detected: {detail}."
        raise FirmwarePreflightError(
            error_code="serial_port",
            details=message,
            suggested_action=(
                "Close the application using the serial port or enable force_claim."
            ),
        )


def reset_serial_port(serial_port: str) -> None:
    """Send a reset pulse over DTR/RTS."""

    _toggle_serial_control_lines(serial_port)


def flash_and_provision(
    serial_port: str,
    ssid: str,
    password: str,
    name: str,
    token: str,
    host_url: str,
    pin_schema: dict | None = None,
    force_claim: bool = False,
) -> str:
    """Flash ESP32, send credentials and switch to Wi-Fi firmware.

    Returns the board MAC address.
    """
    attempt_id = start_flash_attempt(serial_port)

    def record_stage(
        stage: str,
        success: bool,
        error: str | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
        suggested_action: str | None = None,
    ) -> None:
        error_code, derived_action = classify_flash_error(error)
        record_flash_diagnostic(
            attempt_id=attempt_id,
            serial_port=serial_port,
            stage=stage,
            success=success,
            error=error,
            error_code=error_code,
            suggested_action=suggested_action or derived_action,
            stdout=stdout,
            stderr=stderr,
        )

    lock_file = FLASH_LOCK_PATH.open("w")
    fcntl.flock(lock_file, fcntl.LOCK_EX)
    try:
        try:
            usb_bin, wifi_bin = _preflight_firmware_images()

            esptool_cmd = resolve_esptool_command()

            cfg = load_esp_config()
            flash_address = cfg.flash_address or DEFAULT_FLASH_ADDRESS

            audit_serial_port(serial_port, force_claim=force_claim)
        except Exception as exc:
            error_detail = exc.details if isinstance(exc, FirmwarePreflightError) else str(exc)
            suggested_action = exc.suggested_action if isinstance(exc, FirmwarePreflightError) else None
            record_stage("preflight", False, error=error_detail, suggested_action=suggested_action)
            _notify_flash_failure(name, error_detail)
            raise
        else:
            record_stage("preflight", True)

        write_usb = [
            *esptool_cmd,
            '--port',
            serial_port,
            'write_flash',
            flash_address,
            str(usb_bin),
        ]
        write_wifi = [
            *esptool_cmd,
            '--port',
            serial_port,
            'write_flash',
            flash_address,
            str(wifi_bin),
        ]
        read_mac = [*esptool_cmd, '--port', serial_port, 'read_mac']

        try:
            try:
                res = subprocess.run(read_mac, capture_output=True, text=True, check=True)
            except subprocess.CalledProcessError as exc:
                message = _format_process_error(exc)
                record_stage(
                    "read_mac",
                    False,
                    error=message,
                    stdout=exc.stdout,
                    stderr=exc.stderr,
                )
                raise
            except Exception as exc:
                record_stage("read_mac", False, error=str(exc))
                raise
            else:
                record_stage("read_mac", True)

            mac = ''
            m = re.search(r'MAC:\s*([0-9A-Fa-f:]{17})', res.stdout)
            if m:
                mac = m.group(1)

            try:
                subprocess.run(write_usb, check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as exc:
                message = _format_process_error(exc)
                record_stage(
                    "write_usb",
                    False,
                    error=message,
                    stdout=exc.stdout,
                    stderr=exc.stderr,
                )
                raise
            except Exception as exc:
                record_stage("write_usb", False, error=str(exc))
                raise
            else:
                record_stage("write_usb", True)

            _attempt_esptool_run(esptool_cmd, serial_port)
            _toggle_serial_control_lines(serial_port)

            if ssid:
                try:
                    time.sleep(1)
                    with _open_serial_with_retry(serial_port, 115200, timeout=2) as ser:
                        line = (
                            f'WIFI_SSID:{ssid},WIFI_PASS:{password},'
                            f'TOKEN:{token},HOST:{host_url},NAME:{name}\n'
                        )
                        ser.write(line.encode())
                        ser.flush()
                        schema_payload = json.dumps(
                            pin_schema if pin_schema is not None else None
                        )
                        schema_line = f'PINSCHEMA:{schema_payload}\n'
                        schema_timeout = max(1.0, cfg.schema_timeout)
                        max_attempts = 3
                        last_message = ''
                        bootloader_banner_count = 0
                        saw_app_response = False
                        for attempt in range(1, max_attempts + 1):
                            log.info(
                                "Sending PIN schema to %s (attempt %d/%d)",
                                serial_port,
                                attempt,
                                max_attempts,
                            )
                            ser.write(schema_line.encode())
                            ser.flush()
                            deadline = time.monotonic() + schema_timeout
                            last_message = ''
                            while time.monotonic() < deadline:
                                try:
                                    resp = ser.readline()
                                except Exception as exc:
                                    raise RuntimeError(
                                        'Serial connection lost while waiting for ESP32 '
                                        f'response: {exc}'
                                    ) from exc
                                if not resp:
                                    continue
                                received = resp.decode(errors='ignore').strip()
                                if not received:
                                    continue
                                if "ets Jul 29 2019" in received:
                                    bootloader_banner_count += 1
                                    if bootloader_banner_count > 1 and not saw_app_response:
                                        raise RuntimeError("ESP32 stuck in bootloader")
                                    continue
                                saw_app_response = True
                                last_message = received
                                upper = received.upper()
                                if 'invalid header' in received.lower():
                                    raise _invalid_header_runtime_error(
                                        esptool_cmd,
                                        serial_port,
                                        flash_address,
                                        received,
                                    )
                                if upper == 'OK':
                                    log.info("ESP32 accepted PIN schema on %s", serial_port)
                                    break
                                if upper.startswith('ERROR:') or upper.startswith('ERR:'):
                                    raise RuntimeError(
                                        f'PIN schema not accepted ({received})'
                                    )
                            else:
                                if attempt < max_attempts:
                                    log.warning(
                                        "No PIN schema response from %s after %.1fs; retrying with reset",
                                        serial_port,
                                        schema_timeout,
                                    )
                                    _attempt_esptool_run(esptool_cmd, serial_port)
                                    _toggle_serial_control_lines(serial_port)
                                    time.sleep(0.5)
                                    continue
                                detail = last_message or (
                                    'no response received from device '
                                    f'(port={serial_port}, timeout={schema_timeout:.1f}s, '
                                    f'last_message={last_message or "none"})'
                                )
                                lowered = detail.lower()
                                if 'invalid header' in lowered:
                                    raise _invalid_header_runtime_error(
                                        esptool_cmd,
                                        serial_port,
                                        flash_address,
                                        detail,
                                    )
                                raise RuntimeError(
                                    f'PIN schema not accepted ({detail}). If there is no serial output, press EN/RESET and retry.'
                                )
                            break
                except Exception as exc:
                    record_stage("schema_send", False, error=str(exc))
                    raise
                else:
                    record_stage("schema_send", True)
            else:
                record_stage("schema_send", True)

            try:
                subprocess.run(write_wifi, check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as exc:
                message = _format_process_error(exc)
                record_stage(
                    "write_wifi",
                    False,
                    error=message,
                    stdout=exc.stdout,
                    stderr=exc.stderr,
                )
                raise
            except Exception as exc:
                record_stage("write_wifi", False, error=str(exc))
                raise
            else:
                record_stage("write_wifi", True)
        except FirmwarePreflightError as exc:
            _notify_flash_failure(name, exc.details)
            raise
        except subprocess.CalledProcessError as e:
            message = _format_process_error(e)
            _notify_flash_failure(name, message)
            raise RuntimeError(message) from None
        except Exception as e:
            _notify_flash_failure(name, str(e))
            raise RuntimeError(str(e))
        return mac
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()



def recover_and_flash_factory(
    serial_port: str,
    force_claim: bool = False,
) -> dict[str, object]:
    """Flash a full bootable image set for recovery/factory restore."""

    attempt_id = start_flash_attempt(serial_port)

    def record_stage(stage: str, success: bool, error: str | None = None, stdout: str | None = None, stderr: str | None = None) -> None:
        error_code, suggested_action = classify_flash_error(error)
        record_flash_diagnostic(
            attempt_id=attempt_id,
            serial_port=serial_port,
            stage=stage,
            success=success,
            error=error,
            error_code=error_code,
            suggested_action=suggested_action,
            stdout=stdout,
            stderr=stderr,
        )

    manifest = firmware_utils.recover_manifest()
    if not manifest.get('ready'):
        expected = ', '.join(
            f"{item['filename']}@{item['offset']}"
            for item in manifest.get('images', [])
            if item.get('required')
        )
        raise FirmwarePreflightError(
            error_code='recover_images_missing',
            details=f'Recover images are missing or invalid. Expected: {expected}',
            suggested_action='Upload required binaries from the ESP32 UI before running Recover.',
        )

    esptool_cmd = resolve_esptool_command()
    lock_file = FLASH_LOCK_PATH.open('w')
    fcntl.flock(lock_file, fcntl.LOCK_EX)
    try:
        audit_serial_port(serial_port, force_claim=force_claim)
        _preflight_serial_connection(serial_port)
        _preflight_chip_id(esptool_cmd, serial_port)
        record_stage('recover_preflight', True)

        cmd = [*esptool_cmd, '--port', serial_port, 'write_flash']
        for item in manifest.get('images', []):
            if not item.get('exists'):
                continue
            if not item.get('required') and not item.get('valid'):
                continue
            cmd.extend([item['offset'], item['path']])
        try:
            res = _run_esptool_command(cmd)
            record_stage('recover_write', True, stdout=res.stdout, stderr=res.stderr)
        except subprocess.CalledProcessError as exc:
            message = _format_process_error(exc)
            record_stage('recover_write', False, error=message, stdout=exc.stdout, stderr=exc.stderr)
            raise RuntimeError(message) from exc

        _attempt_esptool_run(esptool_cmd, serial_port)
        _toggle_serial_control_lines(serial_port)
        record_stage('recover_reset', True)
        return {
            'attempt_id': attempt_id,
            'command': ' '.join(cmd),
            'manifest': manifest,
        }
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()

def list_serial_ports() -> list:
    """Return a list of available serial port device names."""
    if list_ports is None:
        raise RuntimeError('PySerial missing')
    return [p.device for p in list_ports.comports()]
