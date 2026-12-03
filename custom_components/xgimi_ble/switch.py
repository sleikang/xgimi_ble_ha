"""电源开关（BLE 只能关机，开机依赖广播，故为乐观状态）。"""

from __future__ import annotations

import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble_client import XGimiBleError
from .const import CONF_WAKE_SERVICE, CONF_WAKE_SERVICE_DATA, KEY_CODES
from .entity import XGimiBaseEntity
from .services import async_broadcast_wake

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    entities: list = [XGimiPowerSwitch(entry)]
    entities.extend(XGimiCommandSwitch(entry, key) for key in COMMAND_SWITCHES)
    async_add_entities(entities)


# 局域网开关：进入/退出都是独立 action
COMMAND_SWITCHES: dict[str, tuple[str, str, str, str]] = {
    # key: (名称, 图标, 打开指令, 关闭指令)
    "music_mode": ("音乐模式", "mdi:music", "music_mode", "exit_music_mode"),
    "mute": ("静音", "mdi:volume-off", "mute", "mute"),
}


class XGimiCommandSwitch(XGimiBaseEntity, SwitchEntity):
    """静音与音乐模式。"""

    _attr_assumed_state = True
    _protocol_hint = "仅局域网 TCP"

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, f"switch-{key}")
        self.key = key
        name, icon, self._cmd_on, self._cmd_off = COMMAND_SWITCHES[key]
        self._attr_name = name
        self._attr_icon = icon
        self._is_on: bool | None = None

    @property
    def available(self) -> bool:
        return self.client.lan_command_allowed

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    @property
    def icon(self) -> str:
        """图标跟着状态走，显示的是「按下去会发生什么」。

        静音中 → 显示喇叭（按一下取消静音）；未静音 → 显示静音符号。
        音乐模式中 → 显示 music-off（按一下退出）；否则显示 music。
        """
        if self.key == "mute":
            return "mdi:volume-high" if self._is_on else "mdi:volume-off"
        if self.key == "music_mode":
            return "mdi:music-off" if self._is_on else "mdi:music"
        return self._attr_icon

    async def async_turn_on(self, **kwargs) -> None:
        try:
            await self.client.async_send_command(self._cmd_on)
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        try:
            await self.client.async_send_command(self._cmd_off)
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._is_on = False
        self.async_write_ha_state()


class XGimiPowerSwitch(XGimiBaseEntity, SwitchEntity):
    """投影仪电源。"""

    _attr_name = "电源"
    _attr_icon = "mdi:projector"
    _attr_assumed_state = True
    _protocol_hint = "开机：局域网/蓝牙广播；关机：跟随控制协议"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "power")
        self._is_on: bool | None = None
        self._wake_mode: str | None = None

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    @property
    def available(self) -> bool:
        """电源是唯一允许在设备离线时保持可点的实体（开机靠广播/服务，不依赖设备在线）。"""
        if self.client.wake_configured:
            return True
        if self.client.lan_configured:
            return True
        return self.client.wake_available

    @property
    def extra_state_attributes(self) -> dict:
        attrs = dict(super().extra_state_attributes)
        attrs["开机服务"] = (self.entry.data.get(CONF_WAKE_SERVICE) or "").strip() or "未配置（本机广播）"
        attrs["最近开机方式"] = {
            "service": "ESP32 广播服务",
            "local": "本机 BLE 广播",
        }.get(self._wake_mode or "", "无")
        return attrs

    async def async_turn_on(self, **kwargs) -> None:
        mode = await async_broadcast_wake(
            self.hass,
            self.entry.data["address"],
            self.entry.data.get(CONF_WAKE_SERVICE),
            self.entry.data.get(CONF_WAKE_SERVICE_DATA),
        )
        self._wake_mode = mode
        self._is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        try:
            await self.client.async_send_key(KEY_CODES["power"])
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._is_on = False
        self.async_write_ha_state()
