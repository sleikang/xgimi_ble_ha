"""状态协调器：把 BLE 客户端状态推送给实体。"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .device import XGimiDevice
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class XGimiCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """BLE 是推送式的，这里只做状态快照。"""

    def __init__(self, hass: HomeAssistant, client: XGimiDevice, name: str) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {name}",
            update_interval=None,
        )
        self.client = client
        self.device_name = name
        client.add_listener(self._handle_client_update)

    @callback
    def _handle_client_update(self) -> None:
        self.async_set_updated_data(self.snapshot())

    def snapshot(self) -> dict[str, Any]:
        return {
            "connected": self.client.connected,
            "in_range": self.client.in_range,
            "rssi": self.client.rssi,
            "last_key": self.client.last_key,
            "last_notification": self.client.last_notification,
            "error": self.client.error,
            "transport": self.client.active_transport,
            "state": self.client.state,
            "last_action": self.client.last_action,
        }

    async def async_refresh_state(self) -> None:
        """拉一次 50023 并把回包推给实体。"""
        try:
            await self.client.async_get_state()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("查询设备状态失败: %s", err)
        self.async_set_updated_data(self.snapshot())

    async def _async_update_data(self) -> dict[str, Any]:
        return self.snapshot()

    async def async_shutdown(self) -> None:
        self.client.remove_listener(self._handle_client_update)
        await super().async_shutdown()
