from typing import Callable, List, Optional

try:  # pragma: no cover - allow tests without VLC installed
    import vlc  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    vlc = None  # type: ignore

class Player:
    """Simple audio player using python-vlc.

    Falls back to a no-op implementation when VLC bindings or libraries are
    unavailable so the service can run in limited environments.
    """

    def __init__(self) -> None:
        self._media: Optional[object] = None
        self._loop = False
        self._priority_queue: List[str] = []
        self._clip_queue: List[str] = []
        self._track_queue: List[str] = []
        self._current_path: Optional[str] = None
        self._resume_media: Optional[object] = None
        self._resume_time: int = 0
        self._resume_mode: Optional[str] = None
        self._mode: Optional[str] = None
        self._idle_callback: Optional[Callable[[], None]] = None

        try:
            if vlc is None:
                raise RuntimeError("vlc bindings unavailable")
            self._instance = vlc.Instance()
            self._player = self._instance.media_player_new()
            event_manager = self._player.event_manager()
            event_manager.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_end)
        except Exception:  # pragma: no cover - fallback when VLC missing
            class _DummyPlayer:
                def event_manager(self):
                    return self

                def event_attach(self, *a, **k):
                    return None

                def is_playing(self) -> bool:
                    return False

                def get_media(self):
                    return None

                def media_player_new(self):
                    return self

                def set_media(self, *a, **k):
                    return None

                def play(self):
                    return None

                def pause(self):
                    return None

                def stop(self):
                    return None

                def set_time(self, *a, **k):
                    return None

                def get_time(self):
                    return 0

            self._instance = None
            self._player = _DummyPlayer()

    def _on_end(self, event) -> None:
        if self._loop and self._mode == "track" and self._current_path is not None:
            self._track_queue.append(self._current_path)
        started = self._play_next()
        if not started and self._idle_callback is not None:
            self._idle_callback()

    def _load_media(self, path: str, mode: str) -> None:
        if self._instance is None:  # pragma: no cover - dummy path
            return
        self._media = self._instance.media_new(path)
        self._player.set_media(self._media)
        self._mode = mode
        self._current_path = path

    def load_track(self, path: str) -> None:
        """Load an audio track by file path."""
        self._load_media(path, "track")

    def enqueue_interrupt(self, path: str) -> None:
        """Queue ``path`` to play immediately, pausing current media."""
        if self._player.is_playing() and self._mode != "priority_clip":
            if self._resume_media is None:
                self._resume_media = self._player.get_media()
                self._resume_time = self._player.get_time()
                self._resume_mode = self._mode
            self.pause()
        self._priority_queue.append(path)
        if self._mode != "priority_clip":
            self._play_next()

    def enqueue_clip(self, path: str) -> None:
        """Queue ``path`` as a non-interrupting clip."""
        self._clip_queue.append(path)
        if not self._player.is_playing():
            self._play_next()

    def enqueue_track(self, path: str) -> None:
        """Queue ``path`` as a regular track."""
        self._track_queue.append(path)
        if not self._player.is_playing() and self._resume_media is None and not self._priority_queue:
            self._play_next()

    def play(self) -> None:
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def stop(self) -> None:
        self._player.stop()

    def seek(self, seconds: float) -> None:
        """Seek to ``seconds`` in the current track."""
        milliseconds = int(seconds * 1000)
        self._player.set_time(milliseconds)

    def set_loop(self, loop: bool) -> None:
        """Enable or disable looping of the track queue."""
        self._loop = loop

    def set_idle_callback(self, callback: Optional[Callable[[], None]]) -> None:
        """Register ``callback`` to run when playback stops after a queue drain."""

        self._idle_callback = callback

    def get_queue(self) -> List[str]:
        """Return a copy of the current track queue."""
        return list(self._track_queue)

    def current_track(self) -> Optional[str]:
        """Return the path of the currently loaded media, if any."""

        return self._current_path

    def priority_queue(self) -> List[str]:
        """Return queued interrupt clips waiting to play."""

        return list(self._priority_queue)

    def clip_queue(self) -> List[str]:
        """Return queued non-interrupting clips."""

        return list(self._clip_queue)

    def loop_enabled(self) -> bool:
        """Return the current loop setting."""

        return self._loop

    def clear_queue(self) -> None:
        """Remove all queued tracks."""

        self._track_queue.clear()

    def skip_current(self) -> bool:
        """Stop the current item and immediately start the next entry."""

        had_resume = self._resume_media is not None
        current_path = self._current_path
        current_mode = self._mode

        if self._player.is_playing():
            self.stop()
        elif had_resume:
            self._resume_media = None
            self._resume_time = 0
            self._resume_mode = None

        if self._loop and current_mode == "track" and current_path is not None:
            self._track_queue.append(current_path)

        self._current_path = None
        self._mode = None
        return self._play_next()

    def _play_next(self) -> bool:
        if self._priority_queue:
            path = self._priority_queue.pop(0)
            self._load_media(path, "priority_clip")
            self.play()
            return True
        elif self._resume_media is not None:
            self._player.set_media(self._resume_media)
            self._mode = self._resume_mode
            self.play()
            if self._resume_time:
                self._player.set_time(self._resume_time)
            self._resume_media = None
            self._resume_time = 0
            self._resume_mode = None
            return True
        elif self._track_queue:
            path = self._track_queue.pop(0)
            self._load_media(path, "track")
            self.play()
            return True
        elif self._clip_queue:
            path = self._clip_queue.pop(0)
            self._load_media(path, "clip")
            self.play()
            return True
        self._mode = None
        self._current_path = None
        return False

