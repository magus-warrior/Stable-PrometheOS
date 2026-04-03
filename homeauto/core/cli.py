from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from datetime import datetime, timezone

from . import app, DEVICES, load_cfg, write_pin, _split_schedule, export_config, sched_log
from .state import LOCAL_TZ


def print_service() -> None:
    """Output a minimal systemd service file for PrometheOS."""
    print(
        f"[Unit]\nDescription=PrometheOS\nAfter=network.target\n\n[Service]\nExecStart={sys.executable} {__file__} --debug\nRestart=always\n\n[Install]\nWantedBy=multi-user.target"
    )


def selftest():
    """Run a simple hardware self-test."""
    log = sched_log  # Reuse scheduler logger for simplicity
    log("Starting selftest")
    results = []
    for d in DEVICES:
        if d["type"] == "relay":
            try:
                write_pin(d, 1)
                time.sleep(0.5)
                write_pin(d, 0)
                results.append({"pin": d["pin"], "ok": True})
            except Exception as e:  # pragma: no cover - defensive
                log(f"Selftest failed for pin {d['pin']}: {e}")
                results.append({"pin": d["pin"], "ok": False, "error": str(e)})
    return results


def next_fires_cli(iface: str, pin: int, count: int = 5) -> None:
    """Print the next N fire times for a device."""
    load_cfg(app)
    dev = next((d for d in DEVICES if d["interface"] == iface and d["pin"] == pin), None)
    if not dev:
        print("Device not found")
        return
    rules = dev.get("schedule", [])
    if isinstance(rules, str):
        rules = [rules]
    now_utc = datetime.now(timezone.utc)
    for rtext in rules:
        try:
            from dateutil import rrule

            r = rrule.rrulestr(rtext)
        except Exception:
            rrule_part, _ = _split_schedule(rtext)
            r = rrule.rrulestr(rrule_part)
        print(f"Rule: {rtext}")
        t = r.after(now_utc, inc=True)
        for _ in range(count):
            if not t:
                break
            print("  ", t.astimezone(LOCAL_TZ), t.astimezone(timezone.utc))
            t = r.after(t)


def main() -> None:
    from . import scheduler
    from homeauto.background import start_workers

    log = sched_log
    log("Starting PrometheOS")
    print("Starting PrometheOS")
    if "--install-service" in sys.argv:
        print_service()
        return
    if "--export-config" in sys.argv:
        idx = sys.argv.index("--export-config")
        path = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else "db_backup.json"
        cfg = export_config()
        Path(path).write_text(json.dumps(cfg, indent=2))
        print(f"Exported database to {path}")
        return
    if "--next-fires" in sys.argv:
        idx = sys.argv.index("--next-fires")
        iface = sys.argv[idx + 1]
        pin = int(sys.argv[idx + 2])
        count = int(sys.argv[idx + 3]) if len(sys.argv) > idx + 3 else 5
        next_fires_cli(iface, pin, count)
        return
    if "--selftest" in sys.argv:
        selftest()
    print("Registered routes:")
    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        print(f"  {rule.rule} -> {rule.endpoint}")
    start_workers()
    app.run(host="0.0.0.0", port=5000, threaded=True)


__all__ = ["main", "print_service", "selftest", "next_fires_cli"]
