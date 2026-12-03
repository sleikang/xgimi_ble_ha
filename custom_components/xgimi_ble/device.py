"""通道调度：可指定走蓝牙还是局域网（TCP），默认自动优先局域网。

实体只依赖这一个对象，接口与 XGimiBleClient 完全一致，
所以 remote / button / switch / service 不需要区分走哪条通道。
"""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .ble_client import XGimiBleClient, XGimiBleError, XGimiNotSupported
from .lan_client import XGimiLanClient

_LOGGER = logging.getLogger(__name__)

TRANSPORT_AUTO = "auto"
TRANSPORT_LAN = "lan"
TRANSPORT_BLE = "ble"


class XGimiDevice:
    """两条通道的统一门面。"""

    def __init__(
        self,
        hass: HomeAssistant,
        ble: XGimiBleClient,
        lan: XGimiLanClient | None = None,
        prefer_lan: bool = True,
    ) -> None:
        self.hass = hass
        self.ble = ble
        self.lan = lan
        self.prefer_lan = prefer_lan and lan is not None
        self.address = ble.address
        self.name = ble.name
        self.last_key: int | None = None
        self.last_notification: Any = None
        self.error: str | None = None
        self._active: str = "ble"
        self.last_transport: str | None = None
        self._protocol: str = TRANSPORT_AUTO
        self.wake_service: str = ""  # 外部开机服务名（ESP32 广播网关），非空表示开机不依赖蓝牙
        self.ble_key_service: str = ""  # ESP32 GATT 网关按键服务，非空表示蓝牙按键走它
        self.ble_gateway_sn: str = ""  # 网关广播里要匹配的投影仪 SN（12 位 ASCII，默认取设备 SN）
        self._listeners: list = []
        self._lan_ok_at: float = 0.0

        ble.add_listener(self._handle_child_change)
        if self.lan is not None:
            self.lan.add_listener(self._handle_child_change)

    # ------------------------------------------------------------ 监听透传
    def add_listener(self, callback_fn) -> None:
        self._listeners.append(callback_fn)

    def remove_listener(self, callback_fn) -> None:
        if callback_fn in self._listeners:
            self._listeners.remove(callback_fn)

    @callback
    def _handle_child_change(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("状态回调异常")

    # ------------------------------------------------------------ 状态
    @property
    def lan_configured(self) -> bool:
        return self.lan is not None

    # ------------------------------------------------------------ 协议选择
    @property
    def protocol(self) -> str:
        """当前控制协议：auto / lan / ble。"""
        return self._protocol

    @callback
    def set_protocol(self, mode: str) -> None:
        if mode not in (TRANSPORT_AUTO, TRANSPORT_LAN, TRANSPORT_BLE):
            mode = TRANSPORT_AUTO
        if mode == self._protocol:
            return
        self._protocol = mode
        if mode == TRANSPORT_BLE:
            # 切到蓝牙时先把局域网断掉，避免两条通道同时开着
            if self.lan is not None and self.lan.connected and self.hass is not None:
                self.hass.async_create_task(self.lan.async_disconnect())
            self._active = "ble"
        elif mode == TRANSPORT_LAN and self.lan is not None:
            self._active = "lan"
        _LOGGER.info("控制协议切换为 %s", mode)
        self._handle_child_change()

    @property
    def active_transport(self) -> str:
        return self._active

    @property
    def connected(self) -> bool:
        if self.lan is not None and self.lan.connected:
            return True
        return self.ble.connected

    @property
    def lan_connected(self) -> bool:
        return self.lan.connected if self.lan is not None else False

    @property
    def ble_connected(self) -> bool:
        return self.ble.connected

    @property
    def in_range(self) -> bool:
        if self.lan is not None and self.lan.in_range:
            return True
        return self.ble.in_range

    @property
    def available(self) -> bool:
        """按当前选定的协议判定可用性，与协议下拉完全一致。

        自动 / 强制 TCP：设备不在线（局域网不可达）时只有“电源”可点；
        蓝牙：需在广播范围内或已连接。
        """
        if self._protocol == TRANSPORT_BLE or self.lan is None:
            return self.ble_key_available
        return self.lan_reachable

    @property
    def lan_reachable(self) -> bool:
        """局域网此刻是否真的可达（已连接或 60 秒内成功过）。"""
        return self.lan is not None and (self.lan.connected or self.lan.in_range)

    @property
    def lan_command_allowed(self) -> bool:
        """局域网专属指令此时是否可用（与协议下拉保持一致）。

        自动 / 强制 TCP：必须局域网真的在线，离线一律不可用；
        蓝牙模式：一律不可用。
        """
        if self.lan is None or self._protocol == TRANSPORT_BLE:
            return False
        return self.lan_reachable

    # ------------------------------------------------------------ 开机能力
    @property
    def wake_configured(self) -> bool:
        """是否配置了外部开机服务（配了就不依赖本机蓝牙）。"""
        return bool((self.wake_service or "").strip())

    @property
    def wake_available(self) -> bool:
        """开机按钮是否可用：有外部服务，或本机蓝牙/局域网任一在线。"""
        if self.wake_configured:
            return True
        return self.ble.connected or self.ble.in_range or (
            self.lan is not None and (self.lan.connected or self.lan.in_range)
        )

    @property
    def ble_key_available(self) -> bool:
        """蓝牙按键是否此刻可用：配了 ESP32 GATT 网关就无条件可用，否则看本机蓝牙。"""
        if self.ble_key_service:
            return True
        if self.ble.control_supported is False:
            return False
        return self.ble.connected or self.ble.in_range

    @property
    def state(self) -> dict[str, Any]:
        """解析后的设备状态（50022 信息 + 50023 状态表）。"""
        return self.lan.merged_state if self.lan is not None else {}

    def state_value(self, *keys: str) -> Any:
        return self.lan.state_value(*keys) if self.lan is not None else None

    @property
    def feature_options(self) -> dict[str, dict[str, str]]:
        """50022 功能树里的「父 key → {设备值: 中文名}」。"""
        return self.lan.feature_options if self.lan is not None else {}

    @property
    def last_action(self) -> int | None:
        """局域网最近一次回包的 action（没有蓝牙回传时用于展示协议回传）。"""
        return self.lan.last_action if self.lan is not None else None

    @property
    def last_reply(self) -> dict[str, Any]:
        return self.lan.last_reply if self.lan is not None else {}

    @property
    def rssi(self) -> int | None:
        return self.ble.rssi

    @property
    def lan_host(self) -> str | None:
        return self.lan.host if self.lan is not None else None

    # ------------------------------------------------------------ 连接
    async def async_connect(self, hold_seconds: float | None = None) -> None:
        """按当前协议建链；自动模式先局域网再蓝牙。"""
        if self._protocol == TRANSPORT_BLE:
            await self.ble.async_connect(hold_seconds=hold_seconds)
            self._active = "ble"
            return

        if self.lan is not None:
            try:
                await self.lan.async_connect(hold_seconds=hold_seconds)
                self._active = "lan"
                self._lan_ok_at = time.monotonic()
                return
            except XGimiBleError as err:
                if self._protocol == TRANSPORT_LAN:
                    self.error = f"局域网不可用: {err}"
                    self._handle_child_change()
                    raise XGimiBleError(f"局域网连接失败：{err}") from err
                _LOGGER.debug("局域网连接失败，改用蓝牙: %s", err)
                self.error = f"局域网不可用: {err}"

        if self._protocol == TRANSPORT_LAN:
            raise XGimiBleError("已选定局域网协议，但集成里没有配置投影仪 IP")

        await self.ble.async_connect(hold_seconds=hold_seconds)
        self._active = "ble"

    async def async_disconnect(self) -> None:
        if self.lan is not None and self.lan.connected:
            await self.lan.async_disconnect()
        if self.ble.connected:
            await self.ble.async_disconnect()
        self._active = "ble"

    async def async_heartbeat(self) -> None:
        """心跳顺带保活：未连接时先尝试建连，断开后下一轮自动重连。"""
        if self.lan is None or self._protocol == TRANSPORT_BLE:
            return
        if not self.lan.connected:
            try:
                await self.lan.async_connect()
                _LOGGER.debug("局域网通道已恢复连接 %s", self.lan.host)
            except XGimiBleError as err:
                self.error = f"局域网不可用: {err}"
                self._handle_child_change()
                return
        await self.lan.async_heartbeat()

    # ------------------------------------------------------------ 按键
    async def async_sync_ble_gateway(self) -> None:
        """把网关广播里的投影仪 SN 同步给 ESP32（不按键，仅刷新广播目标）。

        服务名由按键服务推导（`..._xgimi_gatt_key` → `..._xgimi_gatt_target`）。
        失败只写日志，不影响集成加载。
        """
        if not (self.ble_key_service and self.ble_gateway_sn):
            return
        try:
            domain, service = self.ble_key_service.split(".", 1)
        except ValueError:
            return
        target = service[: -len("_key")] + "_target" if service.endswith("_key") else service
        try:
            await self.hass.services.async_call(
                domain, target, {"sn": self.ble_gateway_sn}, blocking=True
            )
            _LOGGER.info("蓝牙网关广播目标已同步：SN=%s", self.ble_gateway_sn)
        except Exception as err:  # noqa: BLE001 - 网关离线时静默
            _LOGGER.debug("同步蓝牙网关广播目标失败（可忽略）：%s", err)

    async def async_send_key(self, code: int, keep_alive: float = 8.0) -> None:
        errors: list[str] = []

        if self._protocol == TRANSPORT_BLE:
            if self.ble_key_service:
                # 走 ESP32 的 GATT Server 网关（投影仪主动连 ESP32，由它 notify 键值）
                try:
                    domain, service = self.ble_key_service.split(".", 1)
                except ValueError as err:
                    raise XGimiBleError(
                        f"蓝牙网关服务名不合法：{self.ble_key_service}（应为 domain.service）"
                    ) from err
                try:
                    payload = {"code": int(code)}
                    if self.ble_gateway_sn:
                        # 顺带把广播里的投影仪 SN 同步成这台设备的 SN（自愈，不怕刷错固件）
                        payload["sn"] = self.ble_gateway_sn
                    await self.hass.services.async_call(
                        domain, service, payload, blocking=True
                    )
                except Exception as err:  # noqa: BLE001 - 服务内部异常统一转成可读错误
                    raise XGimiBleError(f"调用蓝牙网关失败：{err}") from err
                self._active = "ble"
                self.last_transport = "ble"
                self.last_key = code
                self.error = None
                self._handle_child_change()
                return
            if self.ble.control_supported is False:
                raise XGimiBleError(
                    "这台投影仪不支持蓝牙按键（BLE 只用于开机广播）；请把控制协议切到局域网 (TCP)"
                )
            await self.ble.async_send_key(code, keep_alive=keep_alive)
            self._active = "ble"
            self.last_transport = "ble"
            self.last_key = code
            self.error = None
            self._handle_child_change()
            return

        if self.lan is not None:
            try:
                await self.lan.async_send_key(code, keep_alive=keep_alive)
                self._active = "lan"
                self.last_transport = "lan"
                self._lan_ok_at = time.monotonic()
                self.last_key = code
                self.error = None
                self._handle_child_change()
                return
            except XGimiBleError as err:
                errors.append(f"局域网: {err}")
                if self._protocol == TRANSPORT_LAN:
                    self.error = errors[0]
                    self._handle_child_change()
                    raise XGimiBleError(f"局域网发送失败：{err}") from err
                _LOGGER.debug("局域网发按键失败，回落蓝牙: %s", err)
        elif self._protocol == TRANSPORT_LAN:
            raise XGimiBleError("已选定局域网协议，但集成里没有配置投影仪 IP")

        try:
            await self.ble.async_send_key(code, keep_alive=keep_alive)
        except XGimiNotSupported:
            raise
        except XGimiBleError as err:
            errors.append(f"蓝牙: {err}")
            self.error = " / ".join(errors)
            raise XGimiBleError(self.error) from err

        self._active = "ble"
        self.last_transport = "ble"
        self.last_key = code
        self.error = None
        self._handle_child_change()

    async def async_send_lan_key(self, code: int, keep_alive: float = 8.0) -> None:
        """强制走局域网发单个按键（不看协议下拉）。

        用于投影仪 BLE 侧不认、只有 TCP 通道能生效的按键（例如“设置”= menu_long）。
        蓝牙模式下心跳不会保活局域网，这里按需现连。
        """
        if self.lan is None:
            raise XGimiBleError(
                "这个按键只能走局域网（TCP），但集成里没有配置投影仪 IP"
            )
        try:
            await self.lan.async_send_key(code, keep_alive=keep_alive)
        except XGimiBleError as err:
            self.error = f"局域网发送失败: {err}"
            self._handle_child_change()
            raise XGimiBleError(f"局域网发送失败：{err}") from err
        self._active = "lan"
        self.last_transport = "lan"
        self.last_key = code
        self._lan_ok_at = time.monotonic()
        self.error = None
        self._handle_child_change()

    @property
    def lan_key_available(self) -> bool:
        """只走局域网的按键是否可用。

        投影仪 BLE 侧不认这些键（例如 menu_long=14），当前协议选蓝牙时直接判为
        不可用（实体显示「不可用」），避免点了毫无反应。
        """
        if self._protocol == TRANSPORT_BLE:
            return False
        return self.lan is not None

    async def async_send_command(self, name: str, value: Any = None) -> None:
        """局域网专属指令（音量/亮度/图像模式/重启…），蓝牙无法承担。"""
        if self._protocol == TRANSPORT_BLE:
            raise XGimiBleError(
                f"“{name}”只能走局域网（TCP），当前控制协议是蓝牙；请把控制协议切到自动或局域网"
            )
        if self.lan is None:
            raise XGimiBleError("这些指令需要局域网通道，请在选项里填写投影仪 IP")
        try:
            await self.lan.async_send_command(name, value)
            self._active = "lan"
            self.last_transport = "lan"
        except XGimiBleError:
            self.error = self.lan.error
            raise
        self._handle_child_change()

    async def async_send_raw(self, payload: dict[str, Any]) -> None:
        if self.lan is None:
            raise XGimiBleError("需要局域网通道才能发送原始指令")
        await self.lan.async_send_payload(payload)
        self._handle_child_change()

    async def async_get_state(self) -> dict[str, Any]:
        if self.lan is None:
            return {}
        return await self.lan.async_get_state()

    async def async_send_key_name(self, name: str) -> None:
        name = name.strip().lower()
        if name.startswith("raw:"):
            await self.async_send_key(int(name.split(":", 1)[1]))
            return
        from .const import KEY_CODES

        if name not in KEY_CODES:
            raise XGimiBleError(
                f"未知按键 {name}，可用: {', '.join(KEY_CODES)} 或 raw:<整数>"
            )
        await self.async_send_key(KEY_CODES[name])
