"""极米遥控器实体。"""

from __future__ import annotations

import logging

from homeassistant.components.remote import RemoteEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.entity import DeviceInfo

from .ble_client import XGimiBleError
from .const import CONF_MODEL, CONF_WAKE_SERVICE, CONF_WAKE_SERVICE_DATA, DOMAIN, KEY_CODES, MANUFACTURER
from .coordinator import XGimiCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([XGimiRemote(entry)])


class XGimiRemote(RemoteEntity):
    """把协议里的按键值暴露成 remote.send_command。"""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_icon = "mdi:remote"

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry
        runtime = entry.runtime_data
        self.client = runtime.client
        self.coordinator: XGimiCoordinator = runtime.coordinator
        address = entry.data["address"]
        self._attr_unique_id = f"{address}-remote"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            name=entry.data.get(CONF_NAME) or "极米投影仪",
            manufacturer=MANUFACTURER,
            model=entry.data.get(CONF_MODEL) or "XGIMI Projector",
            sw_version=entry.data.get("firmware"),
            connections={("bluetooth", address)},
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self.client.available

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "address": self.entry.data["address"],
            "connected": self.client.connected,
            "transport": self.client.active_transport,
            "控制协议": self.client.protocol,
            "最近一次通道": self.client.last_transport,
            "支持协议": "蓝牙 BLE / 局域网 TCP（跟随控制协议）",
            "lan_host": self.client.lan_host,
            "lan_connected": self.client.lan_connected,
            "ble_connected": self.client.ble_connected,
            "last_key": self.client.last_key,
            "available_keys": sorted(KEY_CODES),
        }

    async def async_send_command(self, command, **_kwargs) -> None:
        for item in command:
            try:
                await self.client.async_send_key_name(str(item))
            except XGimiBleError as err:
                raise HomeAssistantError(str(err)) from err

    async def async_turn_on(self, **kwargs) -> None:
        """开机：优先走配置的开机服务（ESP32 广播），未配置则本机 BLE 广播。"""
        from .services import async_broadcast_wake

        await async_broadcast_wake(
            self.hass,
            self.entry.data["address"],
            self.entry.data.get(CONF_WAKE_SERVICE),
            self.entry.data.get(CONF_WAKE_SERVICE_DATA),
        )

    async def async_turn_off(self, **kwargs) -> None:
        try:
            await self.client.async_send_key_name("power")
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
