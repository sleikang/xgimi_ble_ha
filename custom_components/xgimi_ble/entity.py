"""实体基类。"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .device import XGimiDevice
from .const import CONF_MODEL, DOMAIN, MANUFACTURER
from .coordinator import XGimiCoordinator

TRANSPORT_NAMES = {
    "auto": "自动",
    "lan": "局域网 (TCP)",
    "ble": "蓝牙 (BLE)",
}


class XGimiBaseEntity(CoordinatorEntity[XGimiCoordinator]):
    """统一设备信息、可用性与唯一 ID。"""

    _attr_has_entity_name = True
    # 每个实体自己声明“它能走哪条协议”，在属性里给用户看
    _protocol_hint: str | None = None

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        runtime = entry.runtime_data
        super().__init__(runtime.coordinator)
        self.entry = entry
        self.client: XGimiDevice = runtime.client
        address = entry.data["address"]
        self._attr_unique_id = f"{address}-{key}"
        name = entry.data.get("name") or "极米投影仪"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            name=name,
            manufacturer=MANUFACTURER,
            model=entry.data.get(CONF_MODEL) or "XGIMI Projector",
            connections={("bluetooth", address)},
        )

    @property
    def available(self) -> bool:
        """蓝牙不在线但配了局域网，也应当可操作。"""
        return self.client.available

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._protocol_hint is None:
            return {}
        return {
            "支持协议": self._protocol_hint,
            "当前控制协议": TRANSPORT_NAMES.get(self.client.protocol, self.client.protocol),
            "最近一次通道": TRANSPORT_NAMES.get(self.client.last_transport or "", "无"),
        }
