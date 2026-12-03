"""按键按钮：把遥控键值做成独立 button，方便自动化和语音助手。"""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble_client import XGimiBleError
from .const import KEY_CODES
from .entity import XGimiBaseEntity

_LOGGER = logging.getLogger(__name__)

# 按键 → 图标 / 名称
# 注意：电源不放这里，电源由 switch 平台提供（否则界面上会出现两个「电源」）
BUTTONS: dict[str, tuple[str, str]] = {
    "home": ("mdi:home", "主页"),
    "back": ("mdi:arrow-left", "返回"),
    "menu": ("mdi:menu", "菜单"),
    "menu_long": ("mdi:cog", "设置"),
    "ok": ("mdi:checkbox-blank-circle-outline", "确定"),
    "up": ("mdi:arrow-up", "上"),
    "down": ("mdi:arrow-down", "下"),
    "left": ("mdi:arrow-left-thin", "左"),
    "right": ("mdi:arrow-right-thin", "右"),
    "volume_up": ("mdi:volume-plus", "音量 +"),
    "volume_down": ("mdi:volume-minus", "音量 -"),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    entities: list = [XGimiKeyButton(entry, key) for key in BUTTONS]
    entities.extend(XGimiCommandButton(entry, key) for key in COMMAND_BUTTONS)
    async_add_entities(entities)


# 投影仪 BLE 侧不认识的按键（只有局域网 TCP 通道能生效）
# 证据：TV 端 XgimiKeyEvent.keyModeByBlueTooth 只处理 "0"~"9" 与 "116"，没有 "14"，
# 蓝牙通道发 14（menu_long）会被静默丢弃；而 TCP 侧发 "12" 由 DeviceSettingManager
# 处理，能正常打开设置界面。
LAN_ONLY_KEYS: set[str] = {"menu_long"}


class XGimiKeyButton(XGimiBaseEntity, ButtonEntity):
    """单个遥控按键。"""

    _protocol_hint = "蓝牙 BLE / 局域网 TCP（跟随控制协议）"

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, f"button-{key}")
        self.key = key
        icon, name = BUTTONS[key]
        self._attr_name = name
        self._attr_icon = icon
        if key in LAN_ONLY_KEYS:
            self._protocol_hint = "仅局域网 TCP（蓝牙通道投影仪不识别“设置”键，蓝牙模式下不可用）"

    @property
    def available(self) -> bool:
        if self.key in LAN_ONLY_KEYS:
            return self.client.lan_key_available
        return super().available

    async def async_press(self) -> None:
        try:
            if self.key in LAN_ONLY_KEYS:
                await self.client.async_send_lan_key(KEY_CODES[self.key])
                return
            await self.client.async_send_key(KEY_CODES[self.key])
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err


# 局域网一次性动作（先试局域网，蓝牙通道不支持会明确报错）
COMMAND_BUTTONS: dict[str, tuple[str, str]] = {
    "keystone": ("mdi:grid", "一键梯形校正"),
    "auto_keystone": ("mdi:auto-fix", "自动梯形校正"),
    "auto_focus": ("mdi:image-filter-center-focus", "自动对焦"),
    "close_optical": ("mdi:projector-off", "关闭光机"),
    "dormant": ("mdi:sleep", "休眠"),
    "reboot": ("mdi:restart", "重启"),
    "music_mode": ("mdi:music", "音乐模式"),
    "exit_music_mode": ("mdi:music-off", "退出音乐模式"),
    "screenshot": ("mdi:camera", "截图"),
    "clean_cache": ("mdi:broom", "清理缓存"),
    "app_list": ("mdi:apps", "应用列表"),
    "zoom_ui": ("mdi:arrow-expand-horizontal", "变焦界面"),
}


class XGimiCommandButton(XGimiBaseEntity, ButtonEntity):
    """下发 VcontrolCmd 动作的按钮。"""

    _protocol_hint = "仅局域网 TCP"

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, f"cmd-{key}")
        self.key = key
        icon, name = COMMAND_BUTTONS[key]
        self._attr_name = name
        self._attr_icon = icon

    @property
    def available(self) -> bool:
        return self.client.lan_command_allowed

    async def async_press(self) -> None:
        try:
            await self.client.async_send_command(self.key)
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
