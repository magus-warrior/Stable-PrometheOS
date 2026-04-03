import sys
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import voice_panel as vp


def test_vosk_env_var(tmp_path, monkeypatch):
    # create dummy vosk module
    class DummyModel:
        def __init__(self, path):
            self.path = path

    class DummyRecog:
        def __init__(self, model, rate):
            self.model = model
            self.rate = rate

    dummy = SimpleNamespace(Model=DummyModel, KaldiRecognizer=DummyRecog)
    monkeypatch.setitem(sys.modules, 'vosk', dummy)

    custom = tmp_path / "voskmodel"
    custom.mkdir()
    monkeypatch.setenv('VOSK_MODEL_PATH', str(custom))
    asr = vp.ASR('vosk', rate=8000)
    assert isinstance(asr.recognizer, DummyRecog)
    assert asr.recognizer.model.path == str(custom)
    assert asr.recognizer.rate == 8000


def test_whisper_env_var(tmp_path, monkeypatch):
    custom = tmp_path / "whisper" / "bin"
    custom.parent.mkdir(parents=True)
    custom.write_text("")
    monkeypatch.setenv('WHISPER_BIN', str(custom))
    asr = vp.ASR('whisper')
    assert asr.whisper_bin == custom
