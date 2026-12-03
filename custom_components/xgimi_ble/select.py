"""选项实体：控制协议（蓝牙/TCP 切换）+ 局域网模式类选项。"""

from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .ble_client import XGimiBleError
from .device import TRANSPORT_AUTO, TRANSPORT_BLE, TRANSPORT_LAN
from .entity import TRANSPORT_NAMES, XGimiBaseEntity

_LOGGER = logging.getLogger(__name__)

# key: (名称, 图标, 可选值)
SELECTS: dict[str, tuple[str, str, list[str]]] = {
    "image_mode": (
        "图像模式",
        "mdi:palette",
        [str(i) for i in range(16)],
    ),
    "sound_mode": (
        "声音模式",
        "mdi:surround-sound",
        ["0", "1", "2", "3"],
    ),
    "projection_mode": (
        "投影方式",
        "mdi:projector",
        ["0", "1", "2", "3"],
    ),
    "3d_mode": (
        "3D 模式",
        "mdi:video-3d",
        ["0", "1", "2", "3", "4", "5", "6", "7"],
    ),
    "brightness_mode": (
        "光源模式（色彩）",
        "mdi:palette-swatch",
        ["标准", "冷色", "护眼", "自定义"],
    ),
}

# 需要「中文选项 → 下发给设备的取值」的映射（其余 select 直接下发选项字符串）
# 来源：50022 功能清单 pictureColorMode → lightMode 子项
#   lightModeStandard=0 / lightModeUser=6 / lightModeEye=16 / lightModeLight=17
OPTION_VALUES: dict[str, dict[str, str]] = {
    "brightness_mode": {
        "标准": "0",
        "自定义": "6",
        "护眼": "16",
        "冷色": "17",
    },
}


STATE_KEYS: dict[str, tuple[str, ...]] = {
    "image_mode": ("pictureMode", "imageMode"),
    "sound_mode": ("soundMode", "soundEffect"),
    "projection_mode": ("projectionMode", "deviceMode"),
    "3d_mode": ("current3DFormat", "3dMode"),
    "brightness_mode": ("lightMode",),
}


PROTOCOL_OPTIONS: dict[str, str] = {
    "自动（局域网优先）": TRANSPORT_AUTO,
    "局域网 (TCP)": TRANSPORT_LAN,
    "蓝牙 (BLE)": TRANSPORT_BLE,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    entities: list = [XGimiProtocolSelect(entry)]
    entities.extend(XGimiSelect(entry, key) for key in SELECTS)
    async_add_entities(entities)


class XGimiProtocolSelect(XGimiBaseEntity, SelectEntity, RestoreEntity):
    """切换后续按键/开关走哪条协议；实体本身不变。"""

    _attr_name = "控制协议"
    _attr_icon = "mdi:swap-horizontal"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "protocol")
        self._attr_options = list(PROTOCOL_OPTIONS)
        self._attr_current_option = "自动（局域网优先）"

    @property
    def available(self) -> bool:
        return True

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "生效中": TRANSPORT_NAMES.get(self.client.protocol, self.client.protocol),
            "局域网已连接": self.client.lan_connected,
            "蓝牙已连接": self.client.ble_connected,
            "蓝牙按键可用": self.client.ble_key_available,
            "开机可用": self.client.wake_available,
            "局域网指令可用": self.client.lan_command_allowed,
            "说明": "按键与开关跟随此设置；极米投影仪的 BLE 只做开机广播、不接受按键（App 侧是 GATT Server），所以蓝牙模式下遥控会不可用，遥控请用局域网 (TCP)",
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in self._attr_options:
            self._attr_current_option = last.state
        self.client.set_protocol(PROTOCOL_OPTIONS.get(self._attr_current_option, TRANSPORT_AUTO))

    async def async_select_option(self, option: str) -> None:
        if option not in PROTOCOL_OPTIONS:
            raise HomeAssistantError(f"未知协议选项: {option}")
        self._attr_current_option = option
        self.client.set_protocol(PROTOCOL_OPTIONS[option])
        self.async_write_ha_state()
        self.coordinator.async_set_updated_data(self.coordinator.snapshot())


class XGimiSelect(XGimiBaseEntity, SelectEntity):
    """下发 50025 / 50014 / 50006 / 50026 / 50016 的 mode 值。"""

    _protocol_hint = "仅局域网 TCP"

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, f"select-{key}")
        self.key = key
        name, icon, options = SELECTS[key]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_options = options
        self._attr_current_option = None

    @property
    def available(self) -> bool:
        return self.client.lan_command_allowed

    @property
    def current_option(self) -> str | None:
        if self._attr_current_option is not None:
            return self._attr_current_option
        reverse = {v: k for k, v in OPTION_VALUES.get(self.key, {}).items()}
        for key in STATE_KEYS.get(self.key, ()):
            value = self.client.state_value(key)
            if value is None or value == "":
                continue
            text = str(value)
            if reverse:
                if text not in reverse:
                    continue
                return reverse[text]
            if text not in self._attr_options:
                self._attr_options = [*self._attr_options, text]
            return text
        return None

    @property
    def extra_state_attributes(self) -> dict:
        attrs = dict(super().extra_state_attributes)
        reported = {key: self.client.state_value(key) for key in STATE_KEYS.get(self.key, ())}
        attrs["设备上报"] = {k: v for k, v in reported.items() if v is not None}
        return attrs

    async def async_select_option(self, option: str) -> None:
        value = OPTION_VALUES.get(self.key, {}).get(option, option)
        try:
            await self.client.async_send_command(self.key, value)
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._attr_current_option = option
        self.async_write_ha_state()
        await self.coordinator.async_refresh_state()
