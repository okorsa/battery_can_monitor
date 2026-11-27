"""Registry that connects a protocol key from config.PROTOCOLS to its decoder."""
from __future__ import annotations

import config
from battery_protocol import BatteryStore, NullStore, ProtocolStore
from pylontech_protocol import PylontechStore

# Protocol key -> decoder class. Add a line here when a new protocol gets a decoder.
_STORES: dict[str, type[ProtocolStore]] = {
    "deye_hvmu": BatteryStore,
    "deye_tbd": NullStore,       # no decoder yet: frames are only logged
    "pylontech": PylontechStore,
}


def create_store(protocol_key: str) -> ProtocolStore:
    """Create an empty decoder for the protocol (NullStore for an unknown key)."""
    return _STORES.get(protocol_key, NullStore)()


def protocol_settings(protocol_key: str) -> dict:
    """Settings of the protocol from config.PROTOCOLS."""
    return config.PROTOCOLS[protocol_key]
