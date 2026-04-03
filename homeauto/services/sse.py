"""Lightweight server-sent events utilities with persistent message storage."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import threading
from collections import defaultdict
from typing import Any, Dict, Generator, List, Optional

from sqlalchemy.exc import IntegrityError

from homeauto.extensions import db
from homeauto.models.message import Message


def sign_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return ``payload`` with an optional HMAC signature appended."""

    secret = os.environ.get("HOMEAUTO_SSE_SECRET")
    if not secret:
        return dict(payload)

    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {**payload, "signature": sig}


class AssignmentConflictError(RuntimeError):
    """Raised when a pin/state assignment already exists."""


class SSEService:
    """Manage message storage and server-sent event streams."""

    def __init__(self) -> None:
        self._messages: Dict[int, Dict[str, Any]] = {}
        self._slug_index: Dict[str, int] = {}
        self._listeners: Dict[str, List[queue.Queue]] = defaultdict(list)
        self._lock = threading.Lock()
        self._loaded = False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _ensure_loaded(self) -> None:
        """Populate the in-memory cache from the database on first use."""

        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            for row in Message.query.all():
                self._messages[row.id] = row.to_dict()
                self._slug_index[row.slug] = row.id
            self._loaded = True

    def _assignment_from_payload(
        self, assignment: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        if not assignment:
            return None
        interface = assignment.get("interface")
        pin = assignment.get("pin")
        state = assignment.get("state")
        if interface is None or pin is None or state is None:
            raise ValueError("assignment requires interface, pin, and state")
        try:
            pin_num = int(pin)
        except (TypeError, ValueError) as exc:  # pragma: no cover - sanity guard
            raise ValueError("assignment pin must be an integer") from exc
        try:
            state_val = int(state)
        except (TypeError, ValueError) as exc:  # pragma: no cover - sanity guard
            raise ValueError("assignment state must be an integer") from exc
        if state_val not in (0, 1, 2):
            raise ValueError("assignment state must be 0, 1, or 2")
        return {"interface": str(interface), "pin": pin_num, "state": state_val}

    def _serialize(self, row: Message) -> Dict[str, Any]:
        return row.to_dict()

    # ------------------------------------------------------------------
    # Message management helpers
    # ------------------------------------------------------------------
    def list_messages(self) -> List[Dict[str, Any]]:
        """Return a list of all known messages."""

        self._ensure_loaded()
        with self._lock:
            return [dict(msg) for msg in self._messages.values()]

    def _get_message(self, ident: int | str) -> Dict[str, Any]:
        """Return message by id or slug raising ``KeyError`` if missing."""

        self._ensure_loaded()
        if isinstance(ident, int):
            return self._messages[ident]
        return self._messages[self._slug_index[ident]]

    def create_message(
        self,
        slug: str,
        slides: List[Dict[str, Any]] | None = None,
        clone: int | str | None = None,
        assignment: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a new message and persist it to the database."""

        assignment_dict = self._assignment_from_payload(assignment)

        self._ensure_loaded()

        with self._lock:
            if slug in self._slug_index:
                raise ValueError(f"slug '{slug}' already exists")
            if clone is not None:
                src = self._get_message(clone)
                slides = [dict(s) for s in src.get("slides", [])]
                if assignment_dict is None:
                    assignment_dict = src.get("assignment")
            slides = slides or []

            row = Message(
                slug=slug,
                slides=slides,
                interface_name=(assignment_dict or {}).get("interface"),
                pin=(assignment_dict or {}).get("pin"),
                trigger_state=(assignment_dict or {}).get("state"),
            )
            db.session.add(row)
            try:
                db.session.commit()
            except IntegrityError as exc:
                db.session.rollback()
                detail = str(getattr(exc, "orig", exc))
                if "uix_message_assignment" in detail or "message.interface_name" in detail:
                    raise AssignmentConflictError("pin/state already assigned") from exc
                raise

            msg = self._serialize(row)
            self._messages[row.id] = msg
            self._slug_index[slug] = row.id

        payload_slides = msg.get("slides", [])
        self._broadcast(slug, {"slides": payload_slides})
        for idx, slide in enumerate(payload_slides):
            payload = {"index": idx, **slide}
            self._broadcast(slug, payload)

        return msg

    def upsert_message(
        self,
        slug: str,
        *,
        slides: List[Dict[str, Any]] | None = None,
        assignment: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create or update a message identified by ``slug``."""

        assignment_dict = self._assignment_from_payload(assignment)
        slides = slides or []

        self._ensure_loaded()

        with self._lock:
            msg_id = self._slug_index.get(slug)
            if msg_id is None:
                row = Message(
                    slug=slug,
                    slides=slides,
                    interface_name=(assignment_dict or {}).get("interface"),
                    pin=(assignment_dict or {}).get("pin"),
                    trigger_state=(assignment_dict or {}).get("state"),
                )
                db.session.add(row)
                try:
                    db.session.commit()
                except IntegrityError as exc:
                    db.session.rollback()
                    detail = str(getattr(exc, "orig", exc))
                    if "uix_message_assignment" in detail or "message.interface_name" in detail:
                        raise AssignmentConflictError("pin/state already assigned") from exc
                    raise
                msg = self._serialize(row)
                self._messages[row.id] = msg
                self._slug_index[slug] = row.id
                msg_id = row.id
            else:
                row = Message.query.get(msg_id)
                if row is None:
                    # Stale cache entry; remove and retry creation path.
                    self._slug_index.pop(slug, None)
                    return self.upsert_message(slug, slides=slides, assignment=assignment_dict)
                row.slides = slides
                if assignment_dict is None:
                    row.interface_name = None
                    row.pin = None
                    row.trigger_state = None
                else:
                    row.interface_name = assignment_dict.get("interface")
                    row.pin = assignment_dict.get("pin")
                    row.trigger_state = assignment_dict.get("state")
                db.session.add(row)
                try:
                    db.session.commit()
                except IntegrityError as exc:
                    db.session.rollback()
                    detail = str(getattr(exc, "orig", exc))
                    if "uix_message_assignment" in detail or "message.interface_name" in detail:
                        raise AssignmentConflictError("pin/state already assigned") from exc
                    raise
                msg = self._serialize(row)
                self._messages[msg_id] = msg

        payload_slides = msg.get("slides", [])
        self._broadcast(slug, {"slides": payload_slides})
        for idx, slide in enumerate(payload_slides):
            payload = {"index": idx, **slide}
            self._broadcast(slug, payload)

        return msg

    def delete_message(self, msg_id: int) -> bool:
        """Remove a message and close any active streams."""

        self._ensure_loaded()
        with self._lock:
            msg = self._messages.pop(msg_id, None)
            if not msg:
                return False
            slug = msg["slug"]
            self._slug_index.pop(slug, None)
            listeners = self._listeners.pop(slug, [])
        row = Message.query.get(msg_id)
        if row is not None:
            db.session.delete(row)
            db.session.commit()
        for q in listeners:
            q.put(None)
        return True

    def get_message(self, slug: str) -> Optional[Dict[str, Any]]:
        """Return serialized message by slug if present."""

        try:
            msg = self._get_message(slug)
        except KeyError:
            return None
        return dict(msg)

    def get_message_by_assignment(
        self, interface: str, pin: int, state: int
    ) -> Optional[Dict[str, Any]]:
        """Return the message assigned to ``interface``/``pin``/``state``."""

        self._ensure_loaded()
        with self._lock:
            for msg in self._messages.values():
                assignment = msg.get("assignment")
                if not assignment:
                    continue
                if (
                    assignment.get("interface") == interface
                    and int(assignment.get("pin")) == int(pin)
                    and int(assignment.get("state")) == int(state)
                ):
                    return dict(msg)
        return None

    def has_message(self, slug: str) -> bool:
        """Return ``True`` if ``slug`` exists in the cache."""

        self._ensure_loaded()
        with self._lock:
            return slug in self._slug_index

    # ------------------------------------------------------------------
    # Stream helpers
    # ------------------------------------------------------------------
    def _broadcast(self, slug: str, payload: Dict[str, Any]) -> None:
        signed = sign_payload(payload)
        for q in list(self._listeners.get(slug, [])):
            q.put(signed)

    def publish_slide(self, slug: str, index: int, slide: Dict[str, Any]) -> None:
        """Broadcast an updated slide to subscribers."""

        payload = {"index": index, **slide}
        self._broadcast(slug, payload)

    def stream(self, slug: str) -> Generator[str, None, None]:
        """Yield JSON encoded slide updates for ``slug``."""

        self._ensure_loaded()
        q: queue.Queue = queue.Queue()
        self._listeners[slug].append(q)
        try:
            while True:
                item = q.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            self._listeners[slug].remove(q)


__all__ = ["AssignmentConflictError", "SSEService", "sign_payload"]
