"""极米投影仪集成入口：BLE GATT + 局域网 TCP 双通道。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_register_callback,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from datetime import timedelta

from .ble_client import XGimiBleClient
from .const import (
    CONF_BLE_GATEWAY_SN,
    CONF_BLE_KEY_SERVICE,
    CONF_LAN_AUTH,
    CONF_LAN_IP,
    CONF_LAN_PORT,
    CONF_PREFER_LAN,
    CONF_SN,
    CONF_WAKE_SERVICE,
    DOMAIN,
    LAN_DEFAULT_PORT,
    LAN_HEARTBEAT_SECONDS,
)
from .coordinator import XGimiCoordinator
from .device import XGimiDevice
from .lan_client import XGimiLanClient
from .services import async_register_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.REMOTE,
]


@dataclass
class XGimiRuntimeData:
    """运行时数据。"""

    client: XGimiDevice
    coordinator: XGimiCoordinator
    unsub_bluetooth: Callable[[], None] | None = None


type XGimiConfigEntry = ConfigEntry[XGimiRuntimeData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """注册服务。"""
    hass.data.setdefault(DOMAIN, {})
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: XGimiConfigEntry) -> bool:
    """建立集成实例：局域网优先，蓝牙兜底。"""
    address: str = entry.data[CONF_ADDRESS]
    name: str = entry.data.get(CONF_NAME) or "极米投影仪"

    _async_purge_legacy_entities(hass, entry, address)

    ble = XGimiBleClient(hass, address, name)
    lan: XGimiLanClient | None = None
    lan_ip = (entry.data.get(CONF_LAN_IP) or "").strip()
    if lan_ip:
        lan = XGimiLanClient(
            hass,
            lan_ip,
            int(entry.data.get(CONF_LAN_PORT) or LAN_DEFAULT_PORT),
            entry.data.get(CONF_LAN_AUTH),
            name,
        )
        _LOGGER.debug("已启用局域网通道 %s", lan_ip)
    else:
        _LOGGER.debug("未配置局域网地址，仅使用蓝牙通道")

    device = XGimiDevice(
        hass, ble, lan, prefer_lan=bool(entry.data.get(CONF_PREFER_LAN, True))
    )
    device.wake_service = (entry.data.get(CONF_WAKE_SERVICE) or "").strip()
    device.ble_key_service = (entry.data.get(CONF_BLE_KEY_SERVICE) or "").strip()
    device.ble_gateway_sn = (
        (entry.data.get(CONF_BLE_GATEWAY_SN) or entry.data.get(CONF_SN) or "").strip()
    ).upper()
    coordinator = XGimiCoordinator(hass, device, name)
    await coordinator.async_config_entry_first_refresh()

    if device.ble_key_service and device.ble_gateway_sn:
        # 后台把广播目标 SN 同步给 ESP32（失败只记 debug，不影响加载）
        entry.async_create_background_task(
            hass, device.async_sync_ble_gateway(), f"{DOMAIN} 同步蓝牙网关 SN"
        )

    entry.runtime_data = XGimiRuntimeData(client=device, coordinator=coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    @callback
    def _on_bluetooth(
        service_info: BluetoothServiceInfoBleak, change: BluetoothChange
    ) -> None:
        """收到广播即刷新在线状态与信号强度。"""
        coordinator.async_set_updated_data(coordinator.snapshot())

    entry.runtime_data.unsub_bluetooth = async_register_callback(
        hass,
        _on_bluetooth,
        BluetoothCallbackMatcher(address=address),
        BluetoothScanningMode.PASSIVE,
    )

    unsub_heartbeat: Callable[[], None] | None = None
    if lan is not None:

        async def _bootstrap() -> None:
            """首次建连 + 拉一次设备状态，避免实体显示 unknown。"""
            await device.async_heartbeat()
            await coordinator.async_refresh_state()

        # 首次建连放到后台，避免拖慢集成启动
        entry.async_create_background_task(
            hass, _bootstrap(), f"{DOMAIN} {address} lan-connect"
        )

        async def _heartbeat(_now) -> None:
            await device.async_heartbeat()
            if device.lan_connected:
                await coordinator.async_refresh_state()

        unsub_heartbeat = async_track_time_interval(
            hass, _heartbeat, timedelta(seconds=LAN_HEARTBEAT_SECONDS)
        )

    @callback
    def _unsub_all() -> None:
        if unsub_heartbeat is not None:
            unsub_heartbeat()

    entry.async_on_unload(_unsub_all)

    _LOGGER.info(
        "xgimi_ble 启动：设备 %s，平台 %s",
        address,
        ", ".join(platform.value for platform in PLATFORMS),
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: XGimiConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


# 历史版本遗留的重复实体唯一 ID 后缀（升级后会留下失效条目，先清掉）
LEGACY_UNIQUE_SUFFIXES = ("-button-power", "-switch-power")


@callback
def _async_purge_legacy_entities(hass: HomeAssistant, entry: XGimiConfigEntry, address: str) -> None:
    """删除旧版本留下的重复「电源」实体，避免界面上出现两个电源。"""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    for entity_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        unique_id = entity_entry.unique_id or ""
        if unique_id.startswith(f"{address}-") and unique_id.endswith(LEGACY_UNIQUE_SUFFIXES):
            _LOGGER.info("清理旧版本遗留实体 %s (%s)", entity_entry.entity_id, unique_id)
            registry.async_remove(entity_entry.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: XGimiConfigEntry) -> bool:
    """卸载。"""
    runtime: XGimiRuntimeData = entry.runtime_data
    if runtime.unsub_bluetooth:
        runtime.unsub_bluetooth()
    await runtime.client.async_disconnect()
    await runtime.coordinator.async_shutdown()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
