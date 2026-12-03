"""局域网参数实体：音量、亮度。"""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble_client import XGimiBleError
from .entity import XGimiBaseEntity
from .lan_commands import BRIGHTNESS_LEVEL_MAX

_LOGGER = logging.getLogger(__name__)

NUMBERS: dict[str, tuple[str, str, float, float, float, str]] = {
    # key: (名称, 图标, min, max, step, 单位)
    "volume": ("音量", "mdi:volume-high", 0, 100, 1, "%"),
    # 光机亮度：设备按 1-10 档（App 用档位换算成百分比，10 档 = 100%）
    "brightness": ("亮度", "mdi:brightness-6", 10, 100, 10, "%"),
}

# 每个滑杆在设备状态里的取值键（50022 detail / 50023 state / 50024 功能项）
# 亮度用 50024 key=pictureLight 回包，值是 1-10 档（50022 功能清单里 pictureLight 标的是 "1=10"）
VALUE_KEYS: dict[str, tuple[str, ...]] = {
    "volume": ("currentVolume", "volume"),
    "brightness": ("pictureLight",),
}

# 亮度档位上限见 lan_commands.BRIGHTNESS_LEVEL_MAX

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([XGimiNumber(entry, key) for key in NUMBERS])


class XGimiNumber(XGimiBaseEntity, NumberEntity):

    _protocol_hint = "仅局域网 TCP"
    """局域网参数滑杆，走 50009 / 50017。"""

    _attr_mode = NumberMode.SLIDER
    _attr_assumed_state = False

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry, f"number-{key}")
        self.key = key
        name, icon, minimum, maximum, step, unit = NUMBERS[key]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit or None
        self._value: float | None = None

    @property
    def available(self) -> bool:
        return self.client.lan_command_allowed

    @property
    def native_max_value(self) -> float:
        """音量上限以设备上报的 maxVolume 为准（多数机型是 100）。"""
        if self.key == "volume":
            reported = self.client.state_value("maxVolume")
            try:
                if reported is not None and float(reported) > 0:
                    return float(reported)
            except (TypeError, ValueError):
                pass
        return self._attr_native_max_value

    @property
    def native_value(self) -> float | None:
        keys = VALUE_KEYS.get(self.key)
        state_value = self.client.state_value(*keys) if keys else None
        if state_value is not None:
            try:
                value = float(state_value)
            except (TypeError, ValueError):
                value = None
            else:
                if self.key == "brightness":
                    # 设备回的是 1-10 档，HA 里按百分比展示
                    value = value * (100 / BRIGHTNESS_LEVEL_MAX)
                # 设备上报比本地记忆更可信，顺手刷新一次
                if value != self._value:
                    self._value = value
                return value
        return self._value

    def _to_device_value(self, value: float) -> int:
        """HA 里的百分比 → 设备侧档位。亮度是 1-10 档，10% = 1 档、100% = 10 档。"""
        if self.key == "brightness":
            level = int(round(float(value) / (100 / BRIGHTNESS_LEVEL_MAX)))
            return max(1, min(BRIGHTNESS_LEVEL_MAX, level))
        return int(value)

    async def async_set_native_value(self, value: float) -> None:
        # 亮度按百分比下发（lan_commands.brightness_payload 内部再换算成 1-10 档）
        try:
            await self.client.async_send_command(self.key, int(round(float(value))))
        except XGimiBleError as err:
            raise HomeAssistantError(str(err)) from err
        self._value = float(value)
        self.async_write_ha_state()
        # 改完立即回读，保持滑杆与设备一致
        await self.coordinator.async_refresh_state()

    @property
    def extra_state_attributes(self) -> dict:
        attrs = dict(super().extra_state_attributes)
        keys = VALUE_KEYS.get(self.key)
        attrs["设备上报"] = self.client.state_value(*keys) if keys else None
        if self.key == "brightness":
            attrs["档位"] = self._to_device_value(self._value) if self._value else None
            attrs["说明"] = (
                "光机亮度 1-10 档（action 47000），10 档 = 100%；"
                "当前值来自 50024 key=pictureLight 回读（1-10 档 ×10 = 百分比）"
            )
        return attrs
