"""传感器：信号强度、最后按键、协议回传。"""

from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import KEY_CODES
from .entity import TRANSPORT_NAMES, XGimiBaseEntity

_LOGGER = logging.getLogger(__name__)

KEY_NAMES = {v: k for k, v in KEY_CODES.items()}

# 局域网回包 action → 含义（给「协议回传」属性用）
LAN_ACTION_NAMES: dict[int, str] = {
    50036: "按键回包（status.state）",
    50022: "设备信息（音量/图像模式等）",
    50023: "设备状态表",
    50024: "功能状态（单键查询）",
    10003: "心跳/保活回包",
    50009: "音量设置回包",
    50017: "亮度设置回包",
    50025: "图像模式回包",
    50031: "变焦界面回包",
    46000: "自动对焦回包",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        [
            XGimiRssiSensor(entry),
            XGimiLastKeySensor(entry),
            XGimiNotificationSensor(entry),
            XGimiTransportSensor(entry),
        ]
    )


class XGimiTransportSensor(XGimiBaseEntity, SensorEntity):
    """最近一次指令实际走的通道，用来分辨蓝牙还是 TCP。"""

    _attr_name = "控制通道"
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "transport")

    @property
    def native_value(self) -> str:
        if self.client.last_transport:
            return TRANSPORT_NAMES.get(self.client.last_transport, self.client.last_transport)
        return f"空闲（{TRANSPORT_NAMES.get(self.client.protocol, self.client.protocol)}）"

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "控制协议": TRANSPORT_NAMES.get(self.client.protocol, self.client.protocol),
            "蓝牙按键可用": self.client.ble_key_available,
            "局域网指令可用": self.client.lan_command_allowed,
            "开机可用": self.client.wake_available,
            "开机服务": (self.client.wake_service or "").strip() or "未配置（本机广播）",
            "说明": "极米投影仪的 BLE 只接受「开机广播」，按键必须走局域网 TCP（App 侧是 GATT Server）",
        }


class XGimiRssiSensor(XGimiBaseEntity, SensorEntity):
    """广播信号强度。"""

    _attr_name = "蓝牙信号强度"
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "rssi")

    @property
    def native_value(self) -> int | None:
        return self.client.rssi


class XGimiLastKeySensor(XGimiBaseEntity, SensorEntity):
    """最近一次下发的按键。"""

    _attr_name = "最后按键"
    _attr_icon = "mdi:remote"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "last_key")

    @property
    def native_value(self) -> str | None:
        code = self.client.last_key
        if code is None:
            return None
        return KEY_NAMES.get(code, f"raw:{code}")

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "code": self.client.last_key,
            "通道": TRANSPORT_NAMES.get(self.client.last_transport or "", "无"),
        }


class XGimiNotificationSensor(XGimiBaseEntity, SensorEntity):
    """最近一次协议回传：蓝牙是 200/400，局域网是回包 action。"""

    _attr_name = "协议回传"
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "notification")

    @property
    def native_value(self) -> str | None:
        # 蓝牙在线时优先展示 GATT 回传（200 握手 / 400 断开）
        if self.client.ble_connected and self.client.last_notification is not None:
            code = self.client.last_notification
            if isinstance(code, int):
                if code == 200:
                    return "蓝牙已握手(200)"
                if code == 400:
                    return "蓝牙已断开(400)"
                return f"蓝牙 {code}"
        action = self.client.last_action
        if action is not None:
            return f"TCP {action}"
        if self.client.ble.control_supported is False:
            return "无蓝牙回传（设备不支持 A000）"
        return None

    @property
    def extra_state_attributes(self) -> dict:
        action = self.client.last_action
        return {
            "蓝牙最近回传": self.client.last_notification,
            "蓝牙控制通道": {True: "支持", False: "不支持", None: "未尝试"}.get(
                self.client.ble.control_supported, "未尝试"
            ),
            "局域网最近回包": action,
            "局域网回包含义": LAN_ACTION_NAMES.get(action, ""),
            "完整回包": self.client.last_reply or None,
        }

