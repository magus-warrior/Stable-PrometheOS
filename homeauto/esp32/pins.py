"""ESP32 pin definitions loaded from board-specific schemas."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict

from .flash import resolve_esptool_command

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
DEFAULT_BOARD = "esp32_devkit_v1"


def load_schema(board: str = DEFAULT_BOARD) -> Dict[str, Any]:
    """Load the pin schema for ``board``.

    Parameters
    ----------
    board:
        Identifier matching a JSON file in :data:`SCHEMA_DIR`.

    Returns
    -------
    dict
        Parsed schema with integer pin numbers.
    """
    schema_path = SCHEMA_DIR / f"{board}.json"
    with schema_path.open() as fp:
        data = json.load(fp)
    data["pins"] = {int(k): v for k, v in data.get("pins", {}).items()}
    data["usable_pins"] = [int(p) for p in data.get("usable_pins", [])]
    data["forbidden_pins"] = [int(p) for p in data.get("forbidden_pins", [])]
    return data


def load_pins(board: str = DEFAULT_BOARD) -> Dict[int, Dict[str, Any]]:
    """Return the pin capability map for ``board``."""
    return load_schema(board)["pins"]


# Load the default board schema at import time for compatibility
SCHEMA = load_schema()
ESP32_PIN_MAP = SCHEMA["pins"]
USABLE_PINS = SCHEMA["usable_pins"]
FORBIDDEN_PINS = SCHEMA["forbidden_pins"]

# Mapping of chip identifiers reported by ``esptool.py chip_id`` to board
# schema filenames.  When multiple boards share the same chip type, populate
# this dictionary with their unique chip IDs to disambiguate.  Values should
# omit the ``.json`` extension.
CHIP_ID_TO_BOARD = {
    # Example:
    # "0x123456": "esp32_wrover",
}

# Mapping of chip type names (as reported by esptool) to schema filenames.
# Used when the chip type uniquely identifies the board.
CHIP_NAME_TO_BOARD = {
    "esp32": "esp32_devkit_v1",
    "esp32-c3": "esp32_c3",
    "esp32-s2": "esp32_s2",
    "esp32-s3": "esp32_s3",
}


def detect_board_schema(port: str) -> Dict[str, Any]:
    """Detect the board on ``port`` and return its pin schema.

    The function invokes ``esptool.py chip_id`` to determine the chip type and
    unique identifier.  Known chip IDs can be registered in
    :data:`CHIP_ID_TO_BOARD` to select between multiple board variants sharing a
    chip.  If detection fails, the default board schema is returned.
    """

    try:
        output = subprocess.check_output(
            [*resolve_esptool_command(), "--port", port, "chip_id"],
            stderr=subprocess.STDOUT,
            text=True,
        )
    except Exception as exc:  # pragma: no cover - esptool missing or error
        raise RuntimeError(f"esptool chip_id failed: {exc}")

    chip_name = ""
    chip_id = ""
    for line in output.splitlines():
        line = line.strip()
        if line.lower().startswith("detecting chip type"):
            chip_name = line.split("...")[-1].strip().lower()
        elif line.lower().startswith("chip id:"):
            chip_id = line.split(":", 1)[1].strip().lower()

    board = CHIP_ID_TO_BOARD.get(chip_id) or CHIP_NAME_TO_BOARD.get(
        chip_name, DEFAULT_BOARD
    )
    return load_schema(board)


__all__ = [
    "load_schema",
    "load_pins",
    "ESP32_PIN_MAP",
    "USABLE_PINS",
    "FORBIDDEN_PINS",
    "detect_board_schema",
]
