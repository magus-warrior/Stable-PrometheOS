from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

try:
    import smbus2
except ImportError:  # pragma: no cover - exercised in environments without smbus2
    smbus2 = None


log = logging.getLogger(__name__)

I2CRoute = dict[str, int | None]


class I2CTransport:
    """Shared I²C transport that caches buses and optionally selects mux channels."""

    def __init__(self, *, tolerant: bool = True):
        self.tolerant = tolerant
        self._buses: dict[int, Any] = {}
        self._mux_selected: dict[tuple[int, int], int] = {}
        self._smbus_mod_id: int | None = None

    def normalize_route(self, route: Mapping[str, Any] | None) -> I2CRoute:
        route = route or {}
        bus = route.get('bus', 1)
        mux_addr = route.get('mux_addr')
        channel = route.get('channel')
        return {
            'bus': int(bus),
            'mux_addr': self._parse_optional_int(mux_addr),
            'channel': self._parse_optional_int(channel),
        }

    def route_from_interface(self, iface: Mapping[str, Any], interfaces: Mapping[str, Mapping[str, Any]] | None = None) -> I2CRoute:
        route = {'bus': iface.get('bus', 1)}
        mux_iface_name = iface.get('mux_interface')
        if mux_iface_name and interfaces:
            mux_iface = interfaces.get(str(mux_iface_name))
            if mux_iface and mux_iface.get('type') == 'TCA9548A':
                route['bus'] = mux_iface.get('bus', route['bus'])
                route['mux_addr'] = mux_iface.get('address')
                route['channel'] = iface.get('mux_channel')
        return self.normalize_route(route)

    def with_device(self, route: Mapping[str, Any] | None, action: Callable[[Any], Any]) -> Any:
        route = self.normalize_route(route)
        bus = self._open_bus(int(route['bus']))
        if bus is None:
            return None
        if not self._select_mux(bus, route):
            return None
        try:
            return action(bus)
        except Exception as exc:
            log.warning('I2C transaction failed on route %s: %s', route, exc)
            if not self.tolerant:
                raise
            return None

    def _open_bus(self, bus_num: int):
        smbus_mod = smbus2
        try:
            from homeauto import core as core_mod
            smbus_mod = getattr(core_mod, 'smbus2', smbus_mod)
        except Exception:
            pass
        if smbus_mod is None:
            log.warning('smbus2 missing; using no-op I2C transport')
            return None
        mod_id = id(smbus_mod)
        if self._smbus_mod_id is None:
            self._smbus_mod_id = mod_id
        elif self._smbus_mod_id != mod_id:
            self._buses.clear()
            self._mux_selected.clear()
            self._smbus_mod_id = mod_id
        bus = self._buses.get(bus_num)
        if bus is not None:
            return bus
        try:
            bus = smbus_mod.SMBus(bus_num)
        except Exception as exc:
            log.warning('I2C bus open failed (%s): %s', bus_num, exc)
            if not self.tolerant:
                raise
            return None
        self._buses[bus_num] = bus
        return bus

    def _select_mux(self, bus: Any, route: I2CRoute) -> bool:
        mux_addr = route.get('mux_addr')
        channel = route.get('channel')
        if mux_addr is None or channel is None:
            return True
        if not (0 <= int(channel) <= 7):
            log.warning('Invalid I2C mux channel: %s', channel)
            return False
        key = (int(route['bus']), int(mux_addr))
        if self._mux_selected.get(key) == int(channel):
            return True
        try:
            bus.write_byte(int(mux_addr), 1 << int(channel))
            self._mux_selected[key] = int(channel)
            return True
        except Exception as exc:
            log.warning('I2C mux select failed addr=0x%x channel=%s: %s', int(mux_addr), channel, exc)
            if not self.tolerant:
                raise
            return False

    @staticmethod
    def _parse_optional_int(value: Any) -> int | None:
        if value is None or value == '':
            return None
        if isinstance(value, str):
            return int(value, 0)
        return int(value)


def normalize_i2c_route(raw: Mapping[str, Any] | None, *, interfaces: Mapping[str, Mapping[str, Any]] | None = None, interface_name: str | None = None) -> I2CRoute:
    """Normalize route descriptors from direct payloads or interface configs."""

    transport = I2CTransport()
    if interface_name and interfaces and interface_name in interfaces:
        return transport.route_from_interface(interfaces[interface_name], interfaces)
    return transport.normalize_route(raw)
