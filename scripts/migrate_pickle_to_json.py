#!/usr/bin/env python3
"""Convert legacy pickled columns to JSON."""

import json
import pickle

from sqlalchemy import text

from homeauto.wsgi import create_app
from homeauto.extensions import db


def _convert(value):
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        try:
            return pickle.loads(value)
        except Exception:
            return None
    return value


def migrate():
    app = create_app()
    with app.app_context():
        conn = db.engine.connect()
        trans = conn.begin()
        try:
            # Device.schedule and short_triggers
            rows = conn.execute(text("SELECT id, schedule, short_triggers FROM device"))
            for row in rows:
                sched = _convert(row.schedule)
                trig = _convert(row.short_triggers)
                if sched is not None:
                    conn.execute(
                        text("UPDATE device SET schedule = :val WHERE id = :id"),
                        {"val": json.dumps(sched), "id": row.id},
                    )
                if trig is not None:
                    conn.execute(
                        text("UPDATE device SET short_triggers = :val WHERE id = :id"),
                        {"val": json.dumps(trig), "id": row.id},
                    )

            # AccessLevel.days
            rows = conn.execute(text("SELECT id, days FROM access_level"))
            for row in rows:
                days = _convert(row.days)
                if days is not None:
                    conn.execute(
                        text("UPDATE access_level SET days = :val WHERE id = :id"),
                        {"val": json.dumps(days), "id": row.id},
                    )

            # MessageTemplate.slides
            rows = conn.execute(text("SELECT name, slides FROM message_template"))
            for row in rows:
                slides = _convert(row.slides)
                if slides is not None:
                    conn.execute(
                        text("UPDATE message_template SET slides = :val WHERE name = :name"),
                        {"val": json.dumps(slides), "name": row.name},
                    )
            trans.commit()
        finally:
            conn.close()


if __name__ == "__main__":
    migrate()
