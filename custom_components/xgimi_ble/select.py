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

# key: (名称, 图标) —— 选项名称与下发取值都来自设备 50022 功能树
SELECTS: dict[str, tuple[str, str]] = {
    "image_mode": ("图像模式", "mdi:palette"),
    "sound_mode": ("声音模式", "mdi:surround-sound"),
    "projection_mode": ("投影方式", "mdi:projector"),
    "3d_mode": ("3D 模式", "mdi:video-3d"),
    "brightness_mode": ("光源模式（色彩）", "mdi:palette-swatch"),
}

# select key → 50022 功能树里的父功能 key
FEATURE_KEYS: dict[str, str] = {
    "image_mode": "imageMode",
    "sound_mode": "soundEffect",
    "projection_mode": "projectionSettings",
    "3d_mode": "3d",
    "brightness_mode": "lightMode",
}

# 设备还没回 50022 功能树时的兜底（取值同样来自 RS Pro 2 的功能树实测）
FALLBACK_OPTIONS: dict[str, list[str]] = {
    "image_mode": ["观影", "自定义", "游戏", "办公", "足球", "AI画质"],
    "sound_mode": ["观影", "音乐", "AI音效", "K歌", "体育"],
    "projection_mode": ["正装正投", "吊装正投", "正装背投", "吊装背投"],
    "3d_mode": ["关闭3D", "左右3D", "上下3D", "左右3D转2D", "上下3D转2D"],
    "brightness_mode": ["标准", "冷色", "护眼", "自定义"],
}

FALLBACK_VALUES: dict[str, dict[str, str]] = {
    "image_mode": {"观影": "1", "自定义": "3", "游戏": "4", "办公": "6", "足球": "9", "AI画质": "10"},
    "sound_mode": {"观影": "1", "音乐": "2", "AI音效": "3", "K歌": "4", "体育": "12"},
    "projection_mode": {"正装正投": "0", "吊装正投": "1", "正装背投": "2", "吊装背投": "3"},
    "3d_mode": {"关闭3D": "0", "左右3D": "3", "上下3D": "2", "左右3D转2D": "7", "上下3D转2D": "6"},
    "brightness_mode": {"标准": "0", "冷色": "17", "护眼": "16", "自定义": "6"},
}

STATE_KEYS: dict[str, tuple[str, ...]] = {
    "image_mode": ("imageMode",),
    "sound_mode": ("soundEffect",),
    "projection_mode": ("projectionSettings",),
    "3d_mode": ("3d",),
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
        name, icon = SELECTS[key]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_options = FALLBACK_OPTIONS[key]
        self._attr_current_option = None

    @property
    def available(self) -> bool:
        return self.client.lan_command_allowed

    def _device_options(self) -> dict[str, str]:
        """设备功能树里的 {设备值: 中文名}，没拿到就用兜底表。"""
        feature = FEATURE_KEYS[self.key]
        options = self.client.feature_options.get(feature)
        if options:
            return options
        return {v: k for k, v in FALLBACK_VALUES[self.key].items()}

    @property
    def options(self) -> list[str]:
        names = list(self._device_options().values())
        return names or FALLBACK_OPTIONS[self.key]

    @property
    def current_option(self) -> str | None:
        if self._attr_current_option is not None:
            return self._attr_current_option
        mapping = self._device_options()
        for key in STATE_KEYS.get(self.key, ()):
            value = self.client.state_value(key)
            if value is None or value == "":
                continue
            if str(value) in mapping:
                return mapping[str(value)]
        return None

    @property
    def extra_state_attributes(self) -> dict:
        attrs = dict(super().extra_state_attributes)
        reported = {key: self.client.state_value(key) for key in STATE_KEYS.get(self.key, ())}
        attrs["设备上报"] = {k: v for k, v in reported.items() if v is not None}
        attrs["取值映射"] = self._device_options()
        return attrs

    async def async_select_option(self, option: str) -> None:
        reverse = {name: value for value, name in self._device_options().items()}
        value = reverse.get(option, FALLBACK_VALUES[self.key].get(option, option))
        try:
            await self.client.async_send_command(self.key, value)
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._attr_current_option = option
        self.async_write_ha_state()
        await self.coordinator.async_refresh_state()
