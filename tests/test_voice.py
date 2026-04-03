import voice_panel as vp


def test_parse_toggle():
    intent = vp.parse_intent('turn on kitchen light')
    assert intent == {'action': 'toggle', 'state': 'on', 'device': 'kitchen'}


def test_parse_timer():
    text = 'set timer porch light for 5 minutes'
    intent = vp.parse_intent(text)
    assert intent == {
        'action': 'timer',
        'device': 'porch',
        'num': 5,
        'unit': 'minutes'
    }

