"""Database migration helpers for HomeAuto."""

from __future__ import annotations

import logging

from sqlalchemy import inspect, text

try:  # SQLAlchemy models are optional during documentation builds
    from homeauto.models.ip_trigger import IpTrigger, Profile, IpTriggerProfileAction
except Exception:  # pragma: no cover - fallback when models are unavailable
    IpTrigger = None  # type: ignore[assignment]
    Profile = None  # type: ignore[assignment]
    IpTriggerProfileAction = None  # type: ignore[assignment]
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)


def ensure_strobe_columns(engine: Engine | None) -> None:
    """Add strobe related columns to the ``device`` table when missing.

    The migration is idempotent – it inspects the existing ``device`` table and
    only issues ``ALTER TABLE`` statements for columns that are not already
    present.  The function is resilient to databases that have not yet created
    the ``device`` table (for example, during initial setup) and quietly
    returns in that case.
    """

    if engine is None:  # pragma: no cover - defensive guard
        return

    try:
        inspector = inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table("device"):
        return

    existing = {column["name"] for column in inspector.get_columns("device")}
    statements: list[str] = []
    if "strobe_enabled" not in existing:
        statements.append("ALTER TABLE device ADD COLUMN strobe_enabled BOOLEAN DEFAULT 0")
    if "strobe_rate" not in existing:
        statements.append("ALTER TABLE device ADD COLUMN strobe_rate FLOAT")

    if not statements:
        return

    log.info("Applying strobe column migration")
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))



def ensure_auto_off_columns(engine: Engine | None) -> None:
    """Add relay auto-off columns to the ``device`` table when missing."""

    if engine is None:  # pragma: no cover - defensive guard
        return

    try:
        inspector = inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table("device"):
        return

    existing = {column["name"] for column in inspector.get_columns("device")}
    statements: list[str] = []
    if "auto_off_enabled" not in existing:
        statements.append("ALTER TABLE device ADD COLUMN auto_off_enabled BOOLEAN DEFAULT 0")
    if "auto_off_ms" not in existing:
        statements.append("ALTER TABLE device ADD COLUMN auto_off_ms INTEGER")

    if not statements:
        return

    log.info("Applying relay auto-off column migration")
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))

def ensure_ip_trigger_table(engine: Engine | None) -> None:
    """Create or upgrade the ``ip_trigger`` table used for IP based actions."""

    if engine is None:  # pragma: no cover - defensive guard
        return

    try:
        inspector = inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if IpTrigger is not None and not inspector.has_table("ip_trigger"):
        log.info("Creating ip_trigger table")
        try:
            IpTrigger.__table__.create(bind=engine, checkfirst=True)
        except Exception as exc:  # pragma: no cover - defensive guard
            log.warning("Failed to create ip_trigger table: %s", exc)
        return

    if not inspector.has_table("ip_trigger"):
        return

    existing = {column["name"] for column in inspector.get_columns("ip_trigger")}
    statements: list[str] = []

    def _add(column: str, ddl: str) -> None:
        if column not in existing:
            statements.append(f"ALTER TABLE ip_trigger ADD COLUMN {column} {ddl}")

    _add("name", "VARCHAR(80) NOT NULL")
    _add("label", "VARCHAR(120)")
    _add("ip_address", "VARCHAR(45) NOT NULL")
    _add("device_id", "INTEGER NOT NULL")
    _add("online_action", "TEXT NOT NULL DEFAULT '{}'")
    _add("offline_action", "TEXT NOT NULL DEFAULT '{}'")
    _add("rearm_seconds", "FLOAT NOT NULL DEFAULT 0")
    _add("enabled", "BOOLEAN NOT NULL DEFAULT 1")
    _add("poll_interval_seconds", "FLOAT NOT NULL DEFAULT 5")
    _add("offline_grace_checks", "INTEGER NOT NULL DEFAULT 1")
    _add("online_grace_checks", "INTEGER")
    _add("respect_schedule", "BOOLEAN NOT NULL DEFAULT 1")
    _add("schedule", "TEXT NOT NULL DEFAULT '[]'")
    _add("created_at", "DATETIME DEFAULT CURRENT_TIMESTAMP")
    _add("updated_at", "DATETIME DEFAULT CURRENT_TIMESTAMP")

    if not statements:
        return

    log.info("Applying ip_trigger table migration")
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))



def ensure_profile_tables(engine: Engine | None) -> None:
    """Create profile tables used by IP trigger profile-bound actions."""

    if engine is None:  # pragma: no cover - defensive guard
        return

    try:
        inspector = inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if Profile is not None and not inspector.has_table("profile"):
        log.info("Creating profile table")
        try:
            Profile.__table__.create(bind=engine, checkfirst=True)
        except Exception as exc:  # pragma: no cover - defensive guard
            log.warning("Failed to create profile table: %s", exc)

    if IpTriggerProfileAction is not None and not inspector.has_table("ip_trigger_profile_action"):
        log.info("Creating ip_trigger_profile_action table")
        try:
            IpTriggerProfileAction.__table__.create(bind=engine, checkfirst=True)
        except Exception as exc:  # pragma: no cover - defensive guard
            log.warning("Failed to create ip_trigger_profile_action table: %s", exc)


def ensure_user_password_bootstrap_flag(engine: Engine | None) -> None:
    """Ensure the ``user.password_bootstrap_complete`` column exists."""

    if engine is None:  # pragma: no cover - defensive guard
        return

    try:
        inspector = inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table("user"):
        return

    existing = {column["name"] for column in inspector.get_columns("user")}
    if "password_bootstrap_complete" in existing:
        return

    log.info("Adding user.password_bootstrap_complete column")
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE user ADD COLUMN password_bootstrap_complete BOOLEAN DEFAULT 1"
            )
        )
        conn.execute(
            text(
                "UPDATE user SET password_bootstrap_complete = 1 "
                "WHERE password_bootstrap_complete IS NULL"
            )
        )
        conn.execute(
            text(
                "UPDATE user SET password_bootstrap_complete = 0 "
                "WHERE username = 'admin' AND (password_hash IS NULL OR password_hash = '')"
            )
        )


__all__ = [
    "ensure_ip_trigger_table",
    "ensure_strobe_columns",
    "ensure_auto_off_columns",
    "ensure_profile_tables",
    "ensure_user_password_bootstrap_flag",
]
