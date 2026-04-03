# Voice panel script for the HomeAuto professional automation platform
# Implements simple push-to-talk voice control with Vosk or Whisper ASR.
# Usage: python3 voice_panel.py --engine vosk

import argparse
import os
import json
import tempfile
import subprocess
import re
from pathlib import Path
from typing import Optional
import sqlite3

try:
    import sounddevice as sd
except Exception:
    sd = None  # sounddevice not available

from homeauto.config import (
    DevelopmentConfig,
    TestingConfig,
    ProductionConfig,
    load_config,
)

ENGINE_ENV = 'ENGINE'
DEFAULT_RATE = 16000

_env = os.getenv('HOMEAUTO_ENV', 'development').lower()
_mapping = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
}
DB_FILE = load_config(_mapping.get(_env, DevelopmentConfig)).DB_PATH


def engine_from_db() -> Optional[str]:
    """Return stored ASR engine from the database if available."""
    try:
        conn = sqlite3.connect(DB_FILE)
        cur = conn.execute("SELECT value FROM setting WHERE key='asr_engine'")
        row = cur.fetchone()
        conn.close()
        if row:
            return row[0]
    except Exception:
        pass
    return None


class ASR:
    def __init__(self, engine: str, rate: int = DEFAULT_RATE):
        self.engine = engine
        self.rate = rate
        if engine == 'vosk':
            from vosk import Model, KaldiRecognizer
            model_path = Path(os.getenv('VOSK_MODEL_PATH', '/opt/vosk'))
            if not model_path.exists():
                raise RuntimeError(f'Vosk model not found at {model_path}')
            self.recognizer = KaldiRecognizer(Model(str(model_path)), rate)
        elif engine == 'whisper':
            self.whisper_bin = Path(os.getenv('WHISPER_BIN', 'whisper.cpp/main'))
            if not self.whisper_bin.exists():
                raise RuntimeError(
                    f'whisper.cpp binary not found at {self.whisper_bin}')
        else:
            raise ValueError(f'Unknown engine {engine}')

    def transcribe(self, data: bytes) -> str:
        if self.engine == 'vosk':
            if not self.recognizer.AcceptWaveform(data):
                result = self.recognizer.FinalResult()
            else:
                result = self.recognizer.Result()
            try:
                text = json.loads(result).get('text', '')
            except Exception:
                text = ''
            return text.lower()
        else:  # whisper
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
                f.write(data)
                tmp = f.name
            cmd = [str(self.whisper_bin), '-m', 'models/ggml-tiny.en.bin', '-f', tmp, '-otxt']
            out = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
            Path(tmp).unlink(missing_ok=True)
            return out.stdout.strip().lower()


def record(seconds: int, rate: int = DEFAULT_RATE) -> bytes:
    """Capture audio and return raw PCM bytes."""
    if sd is None:
        raise RuntimeError('sounddevice not installed')
    data = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype='int16')
    sd.wait()
    return data.tobytes()


INTENT_RE = re.compile(r'(turn (on|off) (?P<device>\w+) light)|'
                       r'(set timer (?P<timer_device>\w+) light for (?P<num>\d+) (?P<unit>seconds?|minutes?))')


def parse_intent(text: str) -> Optional[dict]:
    m = INTENT_RE.search(text)
    if not m:
        return None
    if m.group(1):
        return {'action': 'toggle', 'state': m.group(2), 'device': m.group('device')}
    return {
        'action': 'timer',
        'device': m.group('timer_device'),
        'num': int(m.group('num')),
        'unit': m.group('unit'),
    }


def tts(message: str) -> None:
    cmd = ['./piper', '--model', 'voices/en_US-amy-low.onnx', '--text', message, '--output_file', 'tts.wav']
    subprocess.run(cmd, check=False)
    if sd is not None:
        import soundfile as sf
        data, rate = sf.read('tts.wav', dtype='int16')
        sd.play(data, rate)
        sd.wait()
    else:
        subprocess.run(['aplay', 'tts.wav'], check=False)


def dispatch(intent: dict) -> None:
    print('Dispatching', intent)
    # Placeholder for REST/MQTT integration


def main() -> None:
    parser = argparse.ArgumentParser(description='Voice panel for the HomeAuto professional automation platform')
    parser.add_argument('--engine', choices=['vosk', 'whisper'])
    parser.add_argument('--rate', type=int, default=DEFAULT_RATE)
    parser.add_argument('--seconds', type=int, default=4)
    args = parser.parse_args()

    engine = args.engine or engine_from_db() or os.getenv(ENGINE_ENV) or 'vosk'
    recognizer = ASR(engine, rate=args.rate)

    while True:
        input('Press Enter and speak...')
        try:
            audio = record(args.seconds, args.rate)
        except Exception as e:
            print('Recording error:', e)
            continue
        try:
            text = recognizer.transcribe(audio)
        except Exception as e:
            print('ASR error:', e)
            tts('voice engine not ready')
            continue
        print('Heard:', text)
        intent = parse_intent(text)
        if not intent:
            tts("sorry, didn't catch that")
            continue
        dispatch(intent)
        tts(f'OK {intent.get("device")}')


if __name__ == '__main__':
    main()
