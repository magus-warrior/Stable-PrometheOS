"""Message routes providing basic CRUD operations and streaming."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from flask import Response, jsonify, render_template, request, url_for
from markupsafe import escape

import homeauto
from homeauto.services.sse import AssignmentConflictError, SSEService

from . import bp

_shared_service = getattr(homeauto, "SSE_UI_SERVICE", None)
_sse = _shared_service if isinstance(_shared_service, SSEService) else SSEService()

_SLUG_RE = re.compile(r"^[a-z0-9_-]+$")
_DEFAULT_SLIDE_DURATION = 5.0
_PIN_REFRESH_INTERVAL_SECONDS = 2
_ALLOWED_SLIDE_KEYS = {
    "text",
    "lines",
    "color",
    "media",
    "media_type",
    "duration",
    "background",
    "layout",
}

_MISSING = object()


def _prefers_html_response() -> bool:
    """Return ``True`` when the client appears to prefer HTML output."""

    fmt = (request.args.get("format") or "").lower()
    if fmt == "html":
        return True
    if fmt == "json":
        return False
    accept = request.accept_mimetypes
    html_quality = accept.quality("text/html") or 0
    json_quality = accept.quality("application/json") or 0
    return html_quality > json_quality and html_quality > 0


def _detect_pin_state(interface: str, pin: int) -> Optional[int]:
    """Return the most recently observed state for ``interface``/``pin``."""

    try:
        import homeauto  # Lazy import to avoid circular dependencies
    except ImportError:  # pragma: no cover - only triggered when package missing
        return None

    key = (interface, int(pin))
    state_val = homeauto.PIN_STATE.get(key)
    if state_val is not None:
        return int(state_val)

    # Attempt a direct hardware read to refresh the cached state when possible.
    device = next(
        (
            dev
            for dev in getattr(homeauto, "DEVICES", [])
            if dev.get("interface") == interface and int(dev.get("pin", -1)) == int(pin)
        ),
        None,
    )
    if not device:
        return None
    try:
        state_val = homeauto.read_pin(device)
    except Exception:  # pragma: no cover - hardware read failures are logged upstream
        return None
    return int(state_val) if state_val is not None else None


def _resolve_assignment_for_pin(
    interface: str,
    pin: int,
    requested_state: Optional[int],
    detected_state: Optional[int],
) -> Tuple[Optional[Dict[str, Any]], Optional[int]]:
    """Return the best matching assignment for ``interface``/``pin``."""

    states_to_try: List[int] = []

    def _enqueue(state: Optional[int]) -> None:
        if state in (0, 1, 2) and state not in states_to_try:
            states_to_try.append(int(state))

    _enqueue(requested_state)
    _enqueue(detected_state)
    if requested_state in (0, 1):
        _enqueue(2)
    if requested_state is None and detected_state in (0, 1):
        _enqueue(2)
    _enqueue(2)
    _enqueue(1)
    _enqueue(0)

    for state in states_to_try:
        payload = _sse.get_message_by_assignment(interface, pin, state)
        if payload:
            return payload, state
    return None, None


def _normalise_slide(raw: Any) -> Dict[str, Any]:
    """Return a sanitized slide mapping from ``raw`` data."""

    if isinstance(raw, str):
        return {"text": raw, "duration": _DEFAULT_SLIDE_DURATION}
    if isinstance(raw, list):
        return {"lines": [str(item) for item in raw], "duration": _DEFAULT_SLIDE_DURATION}
    if not isinstance(raw, dict):
        raise ValueError("slide must be a mapping, string, or list")

    slide: Dict[str, Any] = {}
    for key, value in raw.items():
        if key not in _ALLOWED_SLIDE_KEYS:
            continue
        if key == "lines":
            slide[key] = [str(item) for item in (value or [])]
            continue
        if key == "duration":
            try:
                duration_val = float(value)
            except (TypeError, ValueError):
                continue
            if duration_val <= 0:
                continue
            slide[key] = duration_val
            continue
        if value is None:
            continue
        slide[key] = value
    slide.setdefault("duration", _DEFAULT_SLIDE_DURATION)
    return slide


@bp.route("/messages", methods=["GET"])
def list_messages() -> Response:
    """Return all current messages."""
    return jsonify(_sse.list_messages())


@bp.route("/messages", methods=["POST"])
def create_or_clone_message() -> Response:
    """Create a new message or clone an existing one.

    Expected JSON payload
    ---------------------
    ``slug``: ``str``
        Unique slug identifying the message.
    ``slides``: ``List`` (optional)
        Slides may be dictionaries with keys such as ``text``, ``media`` or
        ``color``.  Strings are treated as simple text slides and lists are
        interpreted as ``lines`` entries for compatibility with the legacy API.
    ``colors``: ``List[str]`` (optional, legacy)
        Optional colour overrides applied by index when provided alongside
        ``slides``.
    ``clone``: ``int | str`` (optional)
        Id or slug of an existing message to clone slides from.
    ``assignment``: ``Mapping`` (optional)
        Optional mapping describing the pin binding with keys ``interface``,
        ``pin`` and ``state`` (0/1).
    """
    data: Dict[str, Any] = request.get_json(force=True) or {}
    slug = data.get("slug")
    if not slug or not _SLUG_RE.fullmatch(slug):
        return jsonify({"error": "invalid slug"}), 400
    clone = data.get("clone")
    slides_payload: List[Dict[str, Any]] = []
    if clone is None:
        raw_slides = data.get("slides", []) or []
        colors = data.get("colors", []) or []
        if not isinstance(raw_slides, list):
            return jsonify({"error": "slides must be a list"}), 400
        try:
            slides_payload = [_normalise_slide(item) for item in raw_slides]
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        for idx, color in enumerate(colors):
            if idx < len(slides_payload) and color:
                slides_payload[idx].setdefault("color", color)
    assignment = data.get("assignment")
    try:
        msg = _sse.create_message(
            slug=slug, slides=slides_payload, clone=clone, assignment=assignment
        )
    except AssignmentConflictError:
        return jsonify({"error": "assignment already exists"}), 409
    except ValueError as exc:
        status = 409 if "already exists" in str(exc) else 400
        return jsonify({"error": str(exc)}), status
    return jsonify(msg), 201


@bp.route("/messages/<slug>", methods=["PATCH"])
def update_message(slug: str) -> Response:
    """Update an existing message reel."""

    if not _SLUG_RE.fullmatch(slug):
        return jsonify({"error": "invalid slug"}), 400

    existing = _sse.get_message(slug)
    if not existing:
        return jsonify({"error": "unknown message"}), 404

    data: Dict[str, Any] = request.get_json(force=True) or {}

    slides_input = data.get("slides", _MISSING)
    if slides_input is _MISSING:
        slides_payload = [
            dict(slide) if isinstance(slide, dict) else slide
            for slide in (existing.get("slides") or [])
        ]
    else:
        if not isinstance(slides_input, list):
            return jsonify({"error": "slides must be a list"}), 400
        try:
            slides_payload = [_normalise_slide(item) for item in slides_input]
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    assignment_input = data.get("assignment", _MISSING)
    if assignment_input is _MISSING:
        assignment_payload = existing.get("assignment")
    else:
        if assignment_input is not None and not isinstance(assignment_input, dict):
            return jsonify({"error": "assignment must be an object or null"}), 400
        assignment_payload = assignment_input

    try:
        msg = _sse.upsert_message(
            slug, slides=slides_payload, assignment=assignment_payload
        )
    except AssignmentConflictError:
        return jsonify({"error": "assignment already exists"}), 409
    except ValueError as exc:
        status = 409 if "already exists" in str(exc) else 400
        return jsonify({"error": str(exc)}), status

    return jsonify(msg)


@bp.route("/messages/<slug>", methods=["GET"])
def message_stream(slug: str) -> Response:
    """Return SSE stream or a simple HTML page depending on ``Accept``."""
    if not _SLUG_RE.fullmatch(slug):
        return jsonify({"error": "invalid slug"}), 400
    if not _sse.has_message(slug):
        return jsonify({"error": "unknown message"}), 404
    accept = request.headers.get("Accept", "")
    if "text/event-stream" in accept:
        return Response(_sse.stream(slug), mimetype="text/event-stream")
    # Basic HTML placeholder
    return Response(
        f"<html><body>{escape(slug)}</body></html>", mimetype="text/html"
    )


@bp.route("/messages/reels/<slug>", methods=["GET"])
def get_message(slug: str) -> Response:
    """Return the serialized message payload for ``slug``."""

    if not _SLUG_RE.fullmatch(slug):
        return jsonify({"error": "invalid slug"}), 400
    payload = _sse.get_message(slug)
    wants_html = _prefers_html_response()
    if not payload:
        if wants_html:
            return (
                render_template(
                    "messages/reel_viewer.html",
                    slug=slug,
                    reel=None,
                    error_message="Reel not found.",
                    default_duration=_DEFAULT_SLIDE_DURATION,
                ),
                404,
            )
        return jsonify({"error": "not found"}), 404
    if wants_html:
        return render_template(
            "messages/reel_viewer.html",
            slug=slug,
            reel=payload,
            error_message="",
            default_duration=_DEFAULT_SLIDE_DURATION,
            sse_url_template=url_for("messages.message_stream", slug="__slug__"),
            pin_interface="",
            pin_number=None,
            pin_endpoint="",
            pin_refresh_interval=_PIN_REFRESH_INTERVAL_SECONDS,
        )
    return jsonify(payload)


@bp.route("/messages/by-pin/<interface>/<int:pin>", methods=["GET"])
def message_by_pin_combined(interface: str, pin: int) -> Response:
    """Return the assigned message for ``interface``/``pin`` based on state."""

    state_arg = request.args.get("state")
    requested_state: Optional[int] = None
    if state_arg is not None:
        try:
            requested_state = int(state_arg)
        except (TypeError, ValueError):
            return jsonify({"error": "invalid state"}), 400
        if requested_state not in (0, 1, 2):
            return jsonify({"error": "invalid state"}), 400

    detected_state = _detect_pin_state(interface, pin)
    payload, resolved_state = _resolve_assignment_for_pin(
        interface, pin, requested_state, detected_state
    )
    if not payload:
        return jsonify({"error": "not found"}), 404

    wants_html = _prefers_html_response()
    response_payload = dict(payload)
    response_payload["resolved_state"] = resolved_state
    response_payload["requested_state"] = requested_state
    response_payload["detected_state"] = detected_state

    if wants_html:
        return render_template(
            "messages/reel_viewer.html",
            slug=response_payload.get("slug", ""),
            reel=response_payload,
            error_message="",
            default_duration=_DEFAULT_SLIDE_DURATION,
            sse_url_template=url_for("messages.message_stream", slug="__slug__"),
            pin_interface=interface,
            pin_number=pin,
            pin_endpoint=url_for(
                "messages.message_by_pin_combined", interface=interface, pin=pin
            ),
            pin_refresh_interval=_PIN_REFRESH_INTERVAL_SECONDS,
        )
    return jsonify(response_payload)


@bp.route("/messages/by-pin/<interface>/<int:pin>/<int:state>", methods=["GET"])
def message_by_pin(interface: str, pin: int, state: int) -> Response:
    """Return the message assigned to ``interface``/``pin`` for ``state``."""

    if state not in (0, 1, 2):
        return jsonify({"error": "invalid state"}), 400
    payload = _sse.get_message_by_assignment(interface, pin, state)
    if not payload:
        return jsonify({"error": "not found"}), 404
    return jsonify(payload)


@bp.route("/messages/<int:msg_id>", methods=["DELETE"])
def remove_message(msg_id: int) -> Response:
    """Delete a message by integer identifier."""
    if not _sse.delete_message(msg_id):
        return jsonify({"error": "not found"}), 404
    return jsonify({"status": "deleted"})
