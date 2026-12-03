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
    """HA 本机是否通过自带蓝牙直连投影仪（bleak）。

    注意：走 ESP32 网关时投影仪是连到 ESP32，HA 本机并没有直连，
    所以这个传感器会一直是关闭 —— 这是正常的，不代表按键通道不可用。
    """

    _attr_name = "本机蓝牙直连"
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "connected")

    @property
    def is_on(self) -> bool:
        return self.client.ble_connected

    @property
    def available(self) -> bool:
        return True

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "error": self.client.error,
            "本机蓝牙直连": self.client.ble_connected,
            "局域网已连接": self.client.lan_connected,
            "最近一次通道": self.client.last_transport,
        }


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
