"""Message slide routes with optional media uploads."""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from flask import current_app, jsonify, request, url_for
from werkzeug.utils import secure_filename

from . import bp

# Allowed file extensions for uploads
ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".mp4",
    ".mov",
    ".avi",
    ".webm",
}
# Maximum upload size in bytes (5 MB)
MAX_FILE_SIZE = 5 * 1024 * 1024


def _allowed(filename: str) -> bool:
    """Return ``True`` if the file has an allowed extension."""
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def _media_dir(message_id: str) -> Path:
    """Return the directory for media associated with ``message_id``."""
    return Path(current_app.static_folder) / "uploads" / "messages" / message_id


@bp.route("/messages/media", methods=["POST"])
def create_message():
    """Create a new message slide and optionally store an uploaded file."""
    msg_id = str(uuid.uuid4())
    media = request.files.get("media")
    media_url: str | None = None

    if media and media.filename:
        if not _allowed(media.filename):
            return jsonify({"error": "unsupported file type"}), 400
        media.stream.seek(0, os.SEEK_END)
        size = media.stream.tell()
        media.stream.seek(0)
        if size > MAX_FILE_SIZE:
            return jsonify({"error": "file too large"}), 400

        upload_dir = _media_dir(msg_id)
        upload_dir.mkdir(parents=True, exist_ok=True)
        filename = secure_filename(media.filename)
        dest = upload_dir / filename
        media.save(dest)
        media_url = url_for(
            "static",
            filename=f"uploads/messages/{msg_id}/{filename}",
        )

    return jsonify({"id": msg_id, "media": media_url}), 201


@bp.route("/messages/media/<message_id>", methods=["DELETE"])
def delete_media(message_id: str):
    """Delete a message slide and remove associated media files."""
    media_dir = _media_dir(message_id)
    if media_dir.exists():
        shutil.rmtree(media_dir, ignore_errors=True)
    return jsonify({"status": "deleted"})
