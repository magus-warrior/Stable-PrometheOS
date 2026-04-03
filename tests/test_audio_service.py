"""Tests for the :mod:`audio_service` player."""

from unittest.mock import MagicMock, patch

from audio_service import Player


def _mock_vlc():
    """Create a mocked VLC instance and player."""
    instance = MagicMock()
    media_player = MagicMock()
    instance.media_player_new.return_value = media_player
    media_player.event_manager.return_value = MagicMock()
    return instance, media_player


def test_play_and_pause():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media = MagicMock()
    instance.media_new.return_value = media

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.load_track("song.mp3")
        player.play()
        player.pause()

    instance.media_new.assert_called_with("song.mp3")
    media_player.set_media.assert_called_with(media)
    media_player.play.assert_called_once()
    media_player.pause.assert_called_once()


def test_interrupt_resumes_track():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media_track = MagicMock()
    media_clip = MagicMock()
    instance.media_new.side_effect = [media_track, media_clip]

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.load_track("song.mp3")
        player.play()

        media_player.is_playing.return_value = True
        media_player.get_media.return_value = media_track
        media_player.get_time.return_value = 1000

        player.enqueue_interrupt("alert.mp3")
        media_player.pause.assert_called_once()
        assert media_player.play.call_count == 2  # track + interrupt

        media_player.is_playing.return_value = False
        player._on_end(None)

        assert media_player.play.call_count == 3  # resumed track
        media_player.set_media.assert_called_with(media_track)
        media_player.set_time.assert_called_with(1000)


def test_enqueued_tracks_play_in_order():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media1 = MagicMock()
    media2 = MagicMock()
    instance.media_new.side_effect = [media1, media2]

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.enqueue_track("one.mp3")
        media_player.is_playing.return_value = True
        player.enqueue_track("two.mp3")

        assert instance.media_new.call_args_list[0][0][0] == "one.mp3"
        assert media_player.play.call_count == 1

        player._on_end(None)
        assert instance.media_new.call_args_list[1][0][0] == "two.mp3"
        assert media_player.play.call_count == 2


def test_loop_requeues_tracks():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media1 = MagicMock()
    media2 = MagicMock()
    media3 = MagicMock()
    instance.media_new.side_effect = [media1, media2, media3]

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.set_loop(True)
        player.enqueue_track("a.mp3")
        media_player.is_playing.return_value = True
        player.enqueue_track("b.mp3")

        player._on_end(None)
        player._on_end(None)

        assert instance.media_new.call_args_list[2][0][0] == "a.mp3"


def test_idle_callback_invoked_when_queue_drains():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media = MagicMock()
    instance.media_new.return_value = media

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        idle_cb = MagicMock()
        player.set_idle_callback(idle_cb)

        player.enqueue_track("solo.mp3")
        player._on_end(None)

    idle_cb.assert_called_once_with()


def test_idle_callback_not_called_when_looping():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media = MagicMock()
    instance.media_new.return_value = media

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        idle_cb = MagicMock()
        player.set_idle_callback(idle_cb)
        player.set_loop(True)

        player.enqueue_track("repeat.mp3")
        player._on_end(None)

    idle_cb.assert_not_called()


def test_queue_helpers_expose_pending_items():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media_track = MagicMock()
    media_priority = MagicMock()
    instance.media_new.side_effect = [media_track, media_priority]

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.enqueue_track("track.mp3")
        media_player.is_playing.return_value = True
        player.enqueue_interrupt("priority1.mp3")
        player.enqueue_interrupt("priority2.mp3")
        player.enqueue_clip("clip.mp3")

        assert player.current_track() == "priority1.mp3"
        assert player.priority_queue() == ["priority2.mp3"]
        assert player.clip_queue() == ["clip.mp3"]

        priority_list = player.priority_queue()
        priority_list.append("x.mp3")
        assert player.priority_queue() == ["priority2.mp3"]
        assert player.loop_enabled() is False
        player.set_loop(True)
        assert player.loop_enabled() is True


def test_clear_queue_removes_tracks():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media = MagicMock()
    instance.media_new.return_value = media

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.enqueue_track("one.mp3")
        media_player.is_playing.return_value = True
        player.enqueue_track("two.mp3")
        assert player.get_queue() == ["two.mp3"]

        player.clear_queue()
        assert player.get_queue() == []


def test_skip_advances_to_next_track():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False
    media_one = MagicMock()
    media_two = MagicMock()
    instance.media_new.side_effect = [media_one, media_two]

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.enqueue_track("one.mp3")
        media_player.is_playing.return_value = True
        player.enqueue_track("two.mp3")

        media_player.is_playing.return_value = True
        started = player.skip_current()

        assert started is True
        assert instance.media_new.call_args_list[1][0][0] == "two.mp3"


def test_skip_returns_false_without_next_item():
    instance, media_player = _mock_vlc()
    media_player.is_playing.return_value = False

    with patch("audio_service.vlc.Instance", return_value=instance):
        player = Player()
        player.load_track("solo.mp3")
        media_player.is_playing.return_value = True

        started = player.skip_current()

        assert started is False
        assert player.current_track() is None

