"""二元传感器：广播在线、GATT 连接。"""

from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import XGimiBaseEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        [
            XGimiInRangeSensor(entry),
            XGimiConnectedSensor(entry),
            XGimiLanConnectedSensor(entry),
        ]
    )


class XGimiInRangeSensor(XGimiBaseEntity, BinarySensorEntity):
    """是否收到设备广播。"""

    _attr_name = "蓝牙在线"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "in_range")

    @property
    def is_on(self) -> bool:
        return self.client.in_range

    @property
    def available(self) -> bool:
        return True


class XGimiConnectedSensor(XGimiBaseEntity, BinarySensorEntity):
    """与设备的 GATT 连接状态。"""

    _attr_name = "蓝牙已连接"
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "connected")

    @property
    def is_on(self) -> bool:
        return self.client.connected

    @property
    def available(self) -> bool:
        return True

    @property
    def extra_state_attributes(self) -> dict:
        return {"error": self.client.error}


class XGimiLanConnectedSensor(XGimiBaseEntity, BinarySensorEntity):
    """局域网 TCP 通道是否已连上。"""

    _attr_name = "局域网已连接"
    _attr_icon = "mdi:lan-connect"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "lan_connected")

    @property
    def is_on(self) -> bool:
        return self.client.lan_connected

    @property
    def available(self) -> bool:
        return True

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "configured": self.client.lan_configured,
            "host": self.client.lan_host,
            "active_transport": self.client.active_transport,
        }
