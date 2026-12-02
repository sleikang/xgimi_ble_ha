"""极米投影仪 BLE 客户端（协议来自 APK 逆向）。"""

from __future__ import annotations

import asyncio
import logging

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_last_service_info,
)
from homeassistant.core import HomeAssistant

from .const import (
    CHAR_NOTIFY_UUID,
    CHAR_WRITE_UUID,
    CMD_CONNECT,
    CMD_DISCONNECT,
    KEY_CODES,
    PAYLOAD_LENGTH,
    SERVICE_UUID,
    WAKE_MANUFACTURER_ID,
)

_LOGGER = logging.getLogger(__name__)


class XGimiBleError(Exception):
    """BLE 通讯异常。"""


class XGimiNotSupported(XGimiBleError):
    """设备未暴露 A000 服务，无法用 GATT 下发按键。"""


def build_wake_payload(mac: str) -> bytes:
    """构造蓝牙开机广播数据（等价于 BleConfig.buildOpenData）。

    18 字节 = 00 46 | MAC[0:4] | FF FF | MAC[4:6] | FF FF | "2CRKTM"
    """
    parts = mac.replace(":", "").replace("-", "").upper()
    if len(parts) != 12:
        raise ValueError(f"无效的 MAC 地址: {mac}")
    b = [0x00, WAKE_MANUFACTURER_ID]
    b += [int(parts[i : i + 2], 16) for i in range(0, 8, 2)]
    b += [0xFF, 0xFF]
    b += [int(parts[8:10], 16), int(parts[10:12], 16)]
    b += [0xFF, 0xFF]
    b += [int(c) for c in b"2CRKTM"]
    return bytes(b)


class XGimiBleClient:
    """维持与投影仪的 GATT 连接并收发按键。"""

    def __init__(self, hass: HomeAssistant, address: str, name: str) -> None:
        self.hass = hass
        self.address = address
        self.name = name
        self._client = None
        self._lock = asyncio.Lock()
        self._disconnect_timer: asyncio.TimerHandle | None = None
        self.connected = False
        self.control_supported: bool | None = None
        self.last_key: int | None = None
        self.last_notification: int | None = None
        self.error: str | None = None
        self._listeners: list = []

    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify_listeners(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("状态回调异常")

    @property
    def rssi(self) -> int | None:
        info = async_last_service_info(self.hass, self.address, connectable=True)
        return info.rssi if info else None

    @property
    def in_range(self) -> bool:
        return async_last_service_info(
            self.hass, self.address, connectable=True
        ) is not None

    def _get_device(self) -> BLEDevice | None:
        device = async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if device is None:
            _LOGGER.debug("当前没有可连接的 BLE 设备 %s", self.address)
        return device

    async def async_connect(self, hold_seconds: float | None = None) -> None:
        async with self._lock:
            if self._client is not None and self._client.is_connected:
                self.connected = True
                if hold_seconds:
                    self._schedule_disconnect(hold_seconds)
                return

            device = self._get_device()
            if device is None:
                raise XGimiBleError("设备当前不可连接（不在广播范围内或被其他主机占用）")

            try:
                from bleak_retry_connector import (
                    BleakClientWithServiceCache,
                    establish_connection,
                )

                self._client = await establish_connection(
                    BleakClientWithServiceCache,
                    device,
                    self.name,
                    disconnected_callback=self._on_disconnect,
                    max_attempts=2,
                )
            except ImportError:
                from bleak import BleakClient

                self._client = BleakClient(
                    device, disconnected_callback=self._on_disconnect
                )
                await self._client.connect()

            try:
                services = {s.uuid.lower() for s in self._client.services}
            except BleakError as err:
                await self._safe_disconnect()
                raise XGimiBleError(f"读取 GATT 服务失败: {err}") from err

            if SERVICE_UUID not in services:
                await self._safe_disconnect()
                self.control_supported = False
                raise XGimiNotSupported(
                    "投影仪没有暴露 A000 控制通道：极米 App 是自己当 GATT Server、"
                    "投影仪作为客户端连过来的，HA 当中心（client）无法下发按键。"
                    "遥控请把控制协议切到局域网 (TCP)；蓝牙这里只负责开机广播"
                )
            self.control_supported = True

            await self._client.start_notify(CHAR_NOTIFY_UUID, self._on_notify)
            await self._send_raw(CMD_CONNECT)

            self.connected = True
            self.error = None
            _LOGGER.debug("已连接极米设备 %s (%s)", self.name, self.address)
            self._notify_listeners()

            if hold_seconds:
                self._schedule_disconnect(hold_seconds)

    async def async_disconnect(self) -> None:
        async with self._lock:
            if self._client is None:
                self.connected = False
                return
            try:
                if self._client.is_connected:
                    await self._send_raw(CMD_DISCONNECT)
            except (BleakError, EOFError):
                pass
            await self._safe_disconnect()
            self.connected = False
            self._notify_listeners()

    async def _safe_disconnect(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except (BleakError, EOFError):
                pass
            self._client = None

    def _on_disconnect(self, _client) -> None:
        self.connected = False
        self.error = "连接已断开"
        self._notify_listeners()

    def _schedule_disconnect(self, seconds: float) -> None:
        if self._disconnect_timer:
            self._disconnect_timer.cancel()
        loop = asyncio.get_running_loop()
        self._disconnect_timer = loop.call_later(
            seconds, lambda: asyncio.ensure_future(self.async_disconnect())
        )

    async def _send_raw(self, code: int) -> None:
        if self._client is None:
            raise XGimiBleError("尚未连接")
        payload = int(code).to_bytes(PAYLOAD_LENGTH, "little", signed=False)
        await self._client.write_gatt_char(CHAR_WRITE_UUID, payload, response=False)

    async def async_send_key(self, code: int, keep_alive: float = 8.0) -> None:
        if not self.connected or self._client is None:
            await self.async_connect(hold_seconds=keep_alive)
        else:
            self._schedule_disconnect(keep_alive)
        try:
            await self._send_raw(code)
        except (BleakError, EOFError) as err:
            self.connected = False
            self.error = str(err)
            self._notify_listeners()
            raise XGimiBleError(str(err)) from err
        self.last_key = code
        self._notify_listeners()

    async def async_send_key_name(self, name: str) -> None:
        name = name.strip().lower()
        if name.startswith("raw:"):
            await self.async_send_key(int(name.split(":", 1)[1]))
            return
        if name not in KEY_CODES:
            raise XGimiBleError(
                f"未知按键 {name}，可用: {', '.join(KEY_CODES)} 或 raw:<整数>"
            )
        await self.async_send_key(KEY_CODES[name])

    def _on_notify(self, _char, value: bytearray) -> None:
        if not value:
            return
        code = int.from_bytes(bytes(value[:PAYLOAD_LENGTH]), "little")
        self.last_notification = code
        if code == CMD_CONNECT:
            self.connected = True
        elif code == CMD_DISCONNECT:
            self.connected = False
        self._notify_listeners()
