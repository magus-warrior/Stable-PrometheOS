import homeauto


def test_timers_overlapping_pins(tmp_path):
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
        {'interface': 'mcp0', 'pin': 1, 'type': 'relay', 'name': 'r2'},
    ]
    homeauto.INTERFACES = {
        'gpio0': {'type': 'GPIO'},
        'mcp0': {'type': 'MCP23017', 'bus': 1, 'address': '0x20'},
    }
    homeauto.TIMERS.clear()
    homeauto.add_timer('gpio0', 1, 1, 1)
    homeauto.add_timer('mcp0', 1, 1, 0)
    assert ('gpio0', 1) in homeauto.TIMERS
    assert ('mcp0', 1) in homeauto.TIMERS
