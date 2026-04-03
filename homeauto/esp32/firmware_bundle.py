"""Embedded ESP32 firmware bundle.

This module stores deterministic ESP32 firmware images in a compressed,
text-friendly format so they can be reconstructed at runtime without checking
binary blobs into version control.
"""

from __future__ import annotations

import base64
import zlib
from pathlib import Path
from typing import Iterable

# Base85-encoded zlib-compressed firmware payloads.
_BUNDLED = {
    'usb': '''
c%1FVu?+wa5CFhm$PgqX3Jnqam$op6<gU6K5qp)?`Wz?E>hA9D?(XjH?(XjH?(XjHfBpfO3pTz
    ''',
    'wifi': '''
c%1FWp$z~a3;?h_#1RNcCNMMmU-AWakhHEhB06`DoppNF5)ly*5fKp)5fKp)5fKrQFY^GV4=Yy
    ''',
}


def bundled_modes() -> Iterable[str]:
    return _BUNDLED.keys()

def bundled_bytes(mode: str) -> bytes | None:
    payload = _BUNDLED.get(mode)
    if payload is None:
        return None
    normalised = b"".join(payload.encode().split())
    compressed = base64.b85decode(normalised)
    return zlib.decompress(compressed)

def write_bundled_firmware(mode: str, destination: Path) -> bool:
    data = bundled_bytes(mode)
    if data is None:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return True
