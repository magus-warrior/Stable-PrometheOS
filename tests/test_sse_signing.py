import json
import queue
import hmac
import hashlib

from homeauto.services.sse import SSEService


def test_broadcast_signature(monkeypatch):
    monkeypatch.setenv('HOMEAUTO_SSE_SECRET', 'abc123')
    service = SSEService()
    q = queue.Queue()
    service._listeners['foo'].append(q)
    service.publish_slide('foo', 0, {'text': 'hi'})
    payload = q.get_nowait()
    assert 'signature' in payload
    data = {k: v for k, v in payload.items() if k != 'signature'}
    body = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    expected = hmac.new(b'abc123', body, hashlib.sha256).hexdigest()
    assert payload['signature'] == expected
