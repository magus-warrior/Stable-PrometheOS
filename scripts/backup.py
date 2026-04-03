#!/usr/bin/env python3
"""Utility to create backups for the HomeAuto professional automation platform.

This script invokes :func:`homeauto.perform_backup` to write a timestamped
backup JSON file to the directory defined by ``BACKUP_DIR`` in the
application configuration. The path is created automatically if it does not
exist.
"""
from __future__ import annotations

from datetime import datetime
import argparse

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homeauto import perform_backup, LOCAL_TZ, create_app

app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a backup for the HomeAuto professional automation platform")
    parser.add_argument(
        "--time",
        help="Timestamp for the backup in ISO format; defaults to current time",
        default=None,
    )
    args = parser.parse_args()

    now = (
        datetime.fromisoformat(args.time).astimezone(LOCAL_TZ)
        if args.time
        else None
    )
    backup_path = perform_backup(now, app)
    print(f"Backup saved to {backup_path}")


if __name__ == "__main__":
    main()
