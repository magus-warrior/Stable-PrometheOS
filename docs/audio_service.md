# Audio Service

The audio service provides a thin wrapper around `python-vlc` for simple
playback of audio tracks and temporary clips.

## Installation

The service relies on VLC and its Python bindings::

    sudo apt-get install vlc
    pip install python-vlc

## API Usage

```python
from audio_service import Player

player = Player()
player.load_track("song.mp3")
player.play()

# Pause and resume the current track
player.pause()
player.play()

# Play an alert immediately, resuming the track afterwards
player.enqueue_interrupt("alert.mp3")
```

`enqueue_interrupt` pauses any current track, plays the clip, and then resumes
from the previous position. For non-interrupting clips use
`enqueue_clip` instead.

## Examples

- Loop a track:

```python
player.load_track("loop.mp3")
player.set_loop(True)
player.play()
```

- Seek to a position:

```python
player.seek(30)  # seconds
```

These examples show typical usage; see the module's docstrings for full
API details.

## HTTP API

The ``audio_service.main`` module exposes a small HTTP interface powered by
FastAPI. Launch it with ``python3 -m audio_service.main`` (note the dot, not a
path). By default it listens on port ``5001``; set the
``AUDIO_SERVICE_PORT`` environment variable to change the port. Two endpoints
help manage media files:

- ``POST /upload`` accepts ``multipart/form-data`` with a single ``file`` field.
  Files must have ``.mp3``, ``.wav`` or ``.ogg`` extensions and alphanumeric
  names. Uploaded files are stored in the directory specified by the
  ``AUDIO_LIBRARY_PATH`` environment variable, defaulting to ``static/audio``::

      curl -F "file=@track.mp3" http://localhost:5001/upload

- ``GET /tracks`` lists the available audio files as a JSON array::

      {"tracks": ["track.mp3", "alert.ogg"]}

Set ``AUDIO_LIBRARY_PATH`` to change where media is stored. The same directory
is used when resolving track names for playback, so place audio files here or
point the environment variable at an existing library.

### USB sources

Removable storage can be browsed without copying music into the managed
library. The service scans a set of directories (``/media``, ``/run/media`` and
``/mnt`` by default) for mounted devices. Override the search paths by setting
``AUDIO_USB_PATHS`` to a colon-separated list of directories (for example,
``/media/pi:/mnt/music``).

The following endpoints expose USB content:

- ``GET /usb/devices`` – returns the available devices and their identifiers.
- ``GET /usb/browse`` – accepts ``device`` and optional ``path`` query
  parameters and returns folders and playable files within the selection.
- ``POST /usb/play`` – immediately loads and plays a file from removable
  storage. The JSON body must include ``device`` and ``path``.
- ``POST /usb/queue`` – queues a file from removable storage, using the same
  payload as ``/usb/play``.

All USB requests enforce path validation to ensure files remain within the
selected device.
