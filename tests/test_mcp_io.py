import types
import pytest

import homeauto.core as core


def test_mcp_read_retry(monkeypatch):
    calls = {"open": 0, "closed": False}

    class FailingBus:
        def __init__(self, bus):
            self.bus = bus

        def read_byte_data(self, addr, reg):
            raise OSError("io")

        def write_byte_data(self, addr, reg, val):
            pass

        def close(self):
            calls["closed"] = True

    class GoodBus:
        def __init__(self, bus):
            self.bus = bus

        def read_byte_data(self, addr, reg):
            return 0x01

        def write_byte_data(self, addr, reg, val):
            pass

        def close(self):
            calls["closed"] = True

    def SMBus(bus):
        calls["open"] += 1
        return FailingBus(bus) if calls["open"] == 1 else GoodBus(bus)

    monkeypatch.setattr(core, "smbus2", types.SimpleNamespace(SMBus=SMBus))
    mcp = core.MCP(1, 0x20)
    assert mcp.read(0) == 1
    assert calls["open"] == 2
    assert calls["closed"]


def test_mcp_write_retry_failure(monkeypatch):
    class DummyBus:
        def __init__(self, bus):
            pass

        def read_byte_data(self, addr, reg):
            return 0

        def write_byte_data(self, addr, reg, val):
            raise OSError("io")

        def close(self):
            pass

    opens = {"count": 0}

    def SMBus(bus):
        opens["count"] += 1
        return DummyBus(bus)

    monkeypatch.setattr(core, "smbus2", types.SimpleNamespace(SMBus=SMBus))
    mcp = core.MCP(1, 0x20)
    with pytest.raises(IOError) as excinfo:
        mcp.write(0, 1)
    assert "bus 1" in str(excinfo.value)
    assert "0x20" in str(excinfo.value)
    assert opens["count"] == 2


def test_mcp_setup_pull(monkeypatch):
    class DummyBus:
        def __init__(self, bus):
            self.regs = {}

        def read_byte_data(self, addr, reg):
            return self.regs.get(reg, 0)

        def write_byte_data(self, addr, reg, val):
            self.regs[reg] = val

        def close(self):
            pass

    monkeypatch.setattr(core, "smbus2", types.SimpleNamespace(SMBus=DummyBus))
    mcp = core.MCP(1, 0x20)
    mcp.setup(9, 1, "up")
    assert mcp.bus.regs[0x0D] == 0b00000010
    mcp.setup(9, 1, "tri")
    assert mcp.bus.regs[0x0D] == 0
