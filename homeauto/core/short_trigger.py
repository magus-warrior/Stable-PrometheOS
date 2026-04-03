from __future__ import annotations

from typing import Any, Optional, Tuple

ALLOWED_ACTIONS = {"on", "off", "toggle"}


def parse_short_trigger(
    item: Any, default_iface: str | None,
) -> Optional[Tuple[str, int, str, Optional[float], bool, Optional[str], bool]]:
    """Parse a short trigger definition.

    Parameters
    ----------
    item:
        Trigger specification which may be a string, mapping or integer.
    default_iface:
        Interface to use when ``item`` does not specify one.

    Returns
    -------
    (iface, pin, action, timer, force, audio_clip, interrupt) tuple or ``None``
    if the trigger is invalid.
    """

    iface = default_iface.strip() if isinstance(default_iface, str) else default_iface
    pin: Optional[int] = None
    action = "toggle"
    timer: Optional[float] = None
    force = False
    audio: Optional[str] = None
    interrupt = False

    if isinstance(item, str):
        parts = [p.strip() for p in item.split(":")]
        if len(parts) == 5:
            iface, pin_str, action, timer_str, force_str = parts
            try:
                timer = float(timer_str)
            except (TypeError, ValueError):
                return None
            force = force_str.lower() in {"1", "true", "yes", "on"}
        elif len(parts) == 4:
            iface, pin_str, action, timer_str = parts
            try:
                timer = float(timer_str)
            except (TypeError, ValueError):
                return None
        elif len(parts) == 3:
            iface, pin_str, action = parts
        elif len(parts) == 2:
            if parts[1].lower() in ALLOWED_ACTIONS:
                pin_str, action = parts
            else:
                iface, pin_str = parts
        elif len(parts) == 1:
            pin_str = parts[0]
        else:
            return None
        try:
            pin = int(pin_str)
        except (TypeError, ValueError):
            return None
    elif isinstance(item, dict):
        iface = (item.get("interface") if item.get("interface") is not None else iface)
        try:
            pin = int(str(item.get("pin")).strip())
        except (TypeError, ValueError):
            return None
        action = str(item.get("action", "toggle"))
        if item.get("timer") is not None:
            try:
                timer = float(str(item.get("timer")).strip())
            except (TypeError, ValueError):
                return None
        if item.get("force") is not None:
            val = item.get("force")
            if isinstance(val, bool):
                force = val
            else:
                force = str(val).strip().lower() in {"1", "true", "yes", "on"}
        if item.get("audio_clip") is not None:
            audio = str(item.get("audio_clip")).strip() or None
        if item.get("interrupt") is not None:
            val = item.get("interrupt")
            if isinstance(val, bool):
                interrupt = val
            else:
                interrupt = str(val).strip().lower() in {"1", "true", "yes", "on"}
    else:
        try:
            pin = int(item)
        except (TypeError, ValueError):
            return None

    if iface is None or pin is None:
        return None

    action = action.strip().lower()
    if action not in ALLOWED_ACTIONS:
        return None

    iface = str(iface).strip()
    if timer is None:
        return iface, pin, action, None, force, audio, interrupt
    return iface, pin, action, timer, force, audio, interrupt

