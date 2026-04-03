"""Utilities for managing ESP32 firmware images shipped with HomeAuto."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Iterable

from . import firmware_bundle

FIRMWARE_FILES: dict[str, str] = {
    "usb": "firmware_usb_mode.bin",
    "wifi": "firmware_wifi_mode.bin",
}



RECOVER_FLASH_LAYOUT: tuple[tuple[str, str, str, bool], ...] = (
    ("bootloader", "0x1000", "bootloader.bin", True),
    ("boot_app0", "0xe000", "boot_app0.bin", False),
    ("partitions", "0x8000", "partitions.bin", True),
    ("app", "0x10000", "firmware_factory.bin", True),
)


def recover_image_path(kind: str, directory: Path | None = None) -> Path:
    directory = _resolve_directory(directory)
    for image_kind, _offset, filename, _required in RECOVER_FLASH_LAYOUT:
        if image_kind == kind:
            return directory / filename
    raise ValueError(f"unknown recover image kind: {kind!r}")


def recover_manifest(directory: Path | None = None) -> dict[str, object]:
    directory = _resolve_directory(directory)
    images: list[dict[str, object]] = []
    ready = True
    for kind, offset, filename, required in RECOVER_FLASH_LAYOUT:
        path = directory / filename
        exists = path.exists()
        size = path.stat().st_size if exists else 0
        valid = exists and size >= _MIN_FIRMWARE_SIZE_BYTES
        if required and not valid:
            ready = False
        images.append({
            "kind": kind,
            "offset": offset,
            "filename": filename,
            "required": required,
            "path": str(path),
            "exists": exists,
            "size": size,
            "valid": valid,
        })
    return {
        "directory": str(directory),
        "ready": ready,
        "images": images,
    }
_DEFAULT_BASE_URL_SENTINEL = object()

# Canonical location for the prebuilt ESP32 firmware bundle.  A value of ``None``
# means the embedded, text-encoded firmware payloads should be written to disk
# instead of downloading from a remote host.
DEFAULT_FIRMWARE_BASE_URL: str | None = None
DEFAULT_ESP32_FQBN = "esp32:esp32:esp32"
_MIN_FIRMWARE_SIZE_BYTES = 4096


def firmware_directory() -> Path:
    """Return the path to the bundled ESP32 firmware directory."""

    return Path(__file__).resolve().parents[2] / "hardware" / "firmware" / "esp32"


def _resolve_directory(directory: Path | None) -> Path:
    if directory is None:
        directory = firmware_directory()
    return directory


def firmware_path(mode: str, directory: Path | None = None) -> Path:
    """Return the expected path for the firmware image corresponding to *mode*."""

    try:
        filename = FIRMWARE_FILES[mode]
    except KeyError as exc:  # pragma: no cover - defensive programming
        raise ValueError(f"unknown firmware mode: {mode!r}") from exc

    directory = _resolve_directory(directory)
    return directory / filename


def is_placeholder(path: Path) -> bool:
    """Return ``True`` if *path* contains the placeholder stub."""

    try:
        header = path.read_bytes()[:16]
    except FileNotFoundError:
        return False

    return header.startswith(b"binary stub")


def is_truncated(path: Path) -> bool:
    """Return ``True`` if *path* looks too small to be a valid firmware image."""

    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    return size < _MIN_FIRMWARE_SIZE_BYTES


def _download_to_file(url: str, dest: Path) -> None:
    """Download *url* to *dest* atomically."""

    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp_file:
        tmp_path = Path(tmp_file.name)
        try:
            with urllib.request.urlopen(url) as response:  # nosec: trusted user-provided URLs
                shutil.copyfileobj(response, tmp_file)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    tmp_path.replace(dest)


def _normalise_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme:
        # Ensure trailing slash for simple concatenation
        if not base_url.endswith("/"):
            base_url = base_url + "/"
        return base_url

    # Treat as filesystem path otherwise
    path = Path(base_url)
    return path.resolve().as_uri() + "/"


def _find_bin_output(output_dir: Path) -> Path | None:
    for path in output_dir.glob("*.bin"):
        return path
    return None


def _build_from_sketches(directory: Path, modes: Iterable[str]) -> bool:
    """Attempt to build firmware from the bundled Arduino sketches."""

    arduino_cli = shutil.which("arduino-cli")
    if not arduino_cli:
        return False

    fqbn = os.environ.get("HOMEAUTO_ESP32_FQBN", DEFAULT_ESP32_FQBN).strip()
    if not fqbn:
        fqbn = DEFAULT_ESP32_FQBN

    sketches: dict[str, Path] = {}
    for mode in modes:
        sketch = directory / f"firmware_{mode}_mode.ino"
        if not sketch.exists():
            return False
        sketches[mode] = sketch

    sketch_temp_root = Path(tempfile.mkdtemp(prefix="homeauto-esp32-sketches-"))

    for mode, sketch in sketches.items():
        sketch_name = f"firmware_{mode}_mode"
        sketch_dir = sketch_temp_root / sketch_name
        sketch_dir.mkdir(parents=True, exist_ok=True)
        sketch_entrypoint = sketch_dir / f"{sketch_name}.ino"
        sketch_entrypoint.symlink_to(sketch)

        output_dir = Path(tempfile.mkdtemp(prefix=f"homeauto-esp32-{mode}-"))
        cmd = [
            arduino_cli,
            "compile",
            "--fqbn",
            fqbn,
            "--output-dir",
            str(output_dir),
            str(sketch_dir),
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
            )
        except Exception as exc:  # pragma: no cover - optional toolchain
            detail = getattr(exc, "stderr", None) or getattr(exc, "stdout", None) or str(exc)
            raise RuntimeError(
                f"Failed to compile ESP32 firmware ({mode}) using arduino-cli: {detail}"
            ) from exc

        bin_path = _find_bin_output(output_dir)
        if not bin_path:
            stdout = result.stdout.strip()
            stderr = result.stderr.strip()
            detail = stderr or stdout or "no .bin output found"
            raise RuntimeError(
                f"Arduino CLI compile succeeded but no firmware binary was produced ({detail})"
            )

        dest = firmware_path(mode, directory)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bin_path, dest)

    return True


def ensure_firmware_images(
    *,
    force_download: bool = False,
    base_url: str | None | object = _DEFAULT_BASE_URL_SENTINEL,
    modes: Iterable[str] | None = None,
    directory: Path | None = None,
) -> list[Path]:
    """Ensure the ESP32 firmware images are available and not placeholders."""

    directory = _resolve_directory(directory)
    modes = list(modes) if modes is not None else list(FIRMWARE_FILES)

    if base_url is _DEFAULT_BASE_URL_SENTINEL:
        base_url = (
            os.environ.get("HOMEAUTO_FIRMWARE_BASE_URL")
            or DEFAULT_FIRMWARE_BASE_URL
        )
    normalised_url = _normalise_base_url(base_url) if base_url else None

    ensured_paths: list[Path] = []
    missing: list[str] = []

    for mode in modes:
        path = firmware_path(mode, directory)
        needs_download = (
            force_download
            or not path.exists()
            or is_placeholder(path)
            or is_truncated(path)
        )

        if needs_download:
            wrote_from_bundle = False
            if normalised_url:
                try:
                    _download_to_file(normalised_url + path.name, path)
                except urllib.error.URLError as exc:
                    wrote_from_bundle = firmware_bundle.write_bundled_firmware(
                        mode, path
                    )
                    if not wrote_from_bundle:
                        raise RuntimeError(
                            f"Failed to download firmware image {path.name}: {exc}"
                        ) from exc
            else:
                wrote_from_bundle = firmware_bundle.write_bundled_firmware(
                    mode, path
                )

            if not wrote_from_bundle and not normalised_url:
                try:
                    built = _build_from_sketches(directory, [mode])
                except RuntimeError as exc:
                    raise RuntimeError(
                        f"Firmware image {path.name} could not be generated. {exc}"
                    ) from exc
                if not built:
                    missing.append(path.name)

        if path.exists() and is_truncated(path) and not normalised_url:
            try:
                built = _build_from_sketches(directory, [mode])
            except RuntimeError as exc:
                raise RuntimeError(
                    f"Firmware image {path.name} looks incomplete. {exc}"
                ) from exc
            if built:
                if is_truncated(path):
                    missing.append(path.name)
            else:
                missing.append(path.name)

        ensured_paths.append(path)

    if missing:
        joined = ", ".join(missing)
        hint = (
            "Set HOMEAUTO_FIRMWARE_BASE_URL or pass --base-url to download the "
            "official firmware bundle, or install arduino-cli to compile the "
            "bundled sketches automatically. The bundled payloads should "
            "normally be reconstructed automatically; verify your installation "
            "if they cannot be written."
        )
        raise RuntimeError(
            f"Missing or placeholder firmware images: {joined}. {hint}"
        )

    return ensured_paths


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download the ESP32 firmware images for HomeAuto."
    )
    parser.add_argument(
        "--base-url",
        help=(
            "Base URL or local path containing firmware_usb_mode.bin and "
            "firmware_wifi_mode.bin. Defaults to HOMEAUTO_FIRMWARE_BASE_URL "
            "or the built-in bundled images."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Redownload firmware even if non-placeholder files are present.",
    )
    parser.add_argument(
        "modes",
        nargs="*",
        choices=sorted(FIRMWARE_FILES),
        help="Optional firmware modes to download (defaults to all).",
    )
    return parser.parse_args(argv)


def _cli(argv: list[str]) -> int:
    args = _parse_args(argv)
    try:
        ensure_firmware_images(
            force_download=args.force,
            base_url=(
                _DEFAULT_BASE_URL_SENTINEL
                if args.base_url is None
                else args.base_url
            ),
            modes=args.modes,
        )
    except urllib.error.URLError as exc:
        print(f"Failed to download firmware: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m homeauto.esp32.firmware``."""

    if argv is None:
        argv = sys.argv[1:]
    return _cli(argv)


if __name__ == "__main__":  # pragma: no cover - CLI invocation
    raise SystemExit(main())
