"""Configuration helpers for ESP32 tooling values."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

DEFAULT_FLASH_ADDRESS = "0x10000"
DEFAULT_SCHEMA_TIMEOUT = 45.0


@dataclass
class EspConfig:
    esptool_path: str
    serial_port: str
    flash_address: str
    public_url: str
    schema_timeout: float


def _normalize_flash_address(addr: str | None) -> str:
    if not addr:
        return DEFAULT_FLASH_ADDRESS
    trimmed = addr.strip()
    if not trimmed:
        return DEFAULT_FLASH_ADDRESS
    if trimmed.lower().startswith("0x"):
        try:
            value = int(trimmed, 16)
        except ValueError:
            return DEFAULT_FLASH_ADDRESS
    else:
        if not re.fullmatch(r"[0-9a-fA-F]+", trimmed):
            return DEFAULT_FLASH_ADDRESS
        try:
            value = int(trimmed, 16)
        except ValueError:
            return DEFAULT_FLASH_ADDRESS
    return hex(value)


def _normalize_schema_timeout(value: str | None) -> float:
    if not value:
        return DEFAULT_SCHEMA_TIMEOUT
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return DEFAULT_SCHEMA_TIMEOUT
    if parsed <= 0:
        return DEFAULT_SCHEMA_TIMEOUT
    return parsed


def load_esp_config() -> EspConfig:
    return EspConfig(
        esptool_path=os.getenv("HOMEAUTO_ESPTOOL", "").strip(),
        serial_port=os.getenv("HOMEAUTO_ESP_PORT", "").strip(),
        flash_address=_normalize_flash_address(
            os.getenv("HOMEAUTO_ESP_FLASH_ADDRESS", DEFAULT_FLASH_ADDRESS)
        ),
        public_url=os.getenv("HOMEAUTO_PUBLIC_URL", "").strip(),
        schema_timeout=_normalize_schema_timeout(
            os.getenv("HOMEAUTO_ESP_SCHEMA_TIMEOUT")
        ),
    )


__all__ = [
    "EspConfig",
    "load_esp_config",
    "DEFAULT_FLASH_ADDRESS",
    "DEFAULT_SCHEMA_TIMEOUT",
    "_normalize_flash_address",
    "_normalize_schema_timeout",
]
