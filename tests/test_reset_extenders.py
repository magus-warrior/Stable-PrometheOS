import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


class DummyBus:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class DummyMCP:
    def __init__(self, bus, address):
        self.bus = DummyBus()
        self.route = bus
        self.addr = address
        self.writes = []

    def setup(self, pin, direction, pull=None):
        pass

    def read(self, pin):
        return 0

    def write(self, pin, val):
        self.writes.append((pin, val))


def setup_db():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.app.config['LOGIN_DISABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        admin_role = homeauto.Role(id=1, name='admin')
        user_role = homeauto.Role(id=2, name='user')
        homeauto.db.session.add_all([admin_role, user_role])
        admin_user = homeauto.User(id=1, username='admin', password_hash='', role=admin_role)
        reg_user = homeauto.User(id=2, username='user', password_hash='', role=user_role)
        homeauto.db.session.add_all([admin_user, reg_user])
        homeauto.db.session.commit()


def test_reset_extenders_route():
    setup_db()
    homeauto.MCP = DummyMCP
    homeauto.MCP_OBJS.clear()
    homeauto.INTERFACES = {'mcp0': {'type': 'MCP23017', 'bus': 1, 'address': 32}}
    homeauto.DEVICES = [
        {'interface': 'mcp0', 'pin': 0, 'type': 'relay', 'name': 'r1', 'value': 1}
    ]
    homeauto.setup_pins()
    old_obj = homeauto.MCP_OBJS[(1, None, None, 32)]
    assert old_obj.writes[-1] == (0, 1)
    with homeauto.app.test_client() as client:
        resp = client.post('/reset-extenders')
        assert resp.status_code == 302
        with client.session_transaction() as sess:
            sess['_user_id'] = '2'
            sess['_fresh'] = True
        resp = client.post('/reset-extenders')
        assert resp.status_code == 403
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/reset-extenders')
        assert resp.status_code == 200
        assert resp.get_json() == {'ok': True}
    assert old_obj.bus.closed is True
    new_obj = homeauto.MCP_OBJS[(1, None, None, 32)]
    assert new_obj is not old_obj
    assert new_obj.writes[0] == (0, 0)
    assert new_obj.writes[-1] == (0, 1)


def test_reset_extenders_handles_mixed_direct_and_muxed_interfaces():
    setup_db()
    homeauto.MCP = DummyMCP
    homeauto.MCP_OBJS.clear()
    homeauto.I2C_TRANSPORT._mux_selected.clear()
    homeauto.INTERFACES = {
        'mux0': {'type': 'TCA9548A', 'bus': 1, 'address': '0x70'},
        'mcp_direct': {'type': 'MCP23017', 'bus': 1, 'address': 32},
        'mcp_muxed': {
            'type': 'MCP23017',
            'address': 32,
            'mux_interface': 'mux0',
            'mux_channel': 3,
        },
    }
    homeauto.DEVICES = [
        {'interface': 'mcp_direct', 'pin': 0, 'type': 'relay', 'name': 'd0', 'value': 1},
        {'interface': 'mcp_muxed', 'pin': 1, 'type': 'relay', 'name': 'm1', 'value': 1},
    ]
    homeauto.setup_pins()

    old_direct = homeauto.MCP_OBJS[(1, None, None, 32)]
    old_muxed = homeauto.MCP_OBJS[(1, 0x70, 3, 32)]
    assert old_direct.writes[-1] == (0, 1)
    assert old_muxed.writes[-1] == (1, 1)

    class FakeBus:
        def __init__(self):
            self.selects = []
            self.closed = False

        def write_byte(self, addr, val):
            self.selects.append((addr, val))

        def close(self):
            self.closed = True

    mux_bus = FakeBus()

    class FakeSMBusModule:
        @staticmethod
        def SMBus(bus_num):
            assert bus_num == 1
            return mux_bus

    old_smbus = homeauto.smbus2
    homeauto.smbus2 = FakeSMBusModule

    try:
        with homeauto.app.test_client() as client:
            with client.session_transaction() as sess:
                sess['_user_id'] = '1'
                sess['_fresh'] = True
            resp = client.post('/reset-extenders')
            assert resp.status_code == 200
            assert resp.get_json() == {'ok': True}
    finally:
        homeauto.smbus2 = old_smbus

    assert old_direct.bus.closed is True
    assert old_muxed.bus.closed is True
    assert mux_bus.selects == [(0x70, 1 << 3)]

    new_direct = homeauto.MCP_OBJS[(1, None, None, 32)]
    new_muxed = homeauto.MCP_OBJS[(1, 0x70, 3, 32)]
    assert new_direct is not old_direct
    assert new_muxed is not old_muxed
    assert (0, 0) in new_direct.writes and (0, 1) in new_direct.writes
    assert (1, 0) in new_muxed.writes and (1, 1) in new_muxed.writes
