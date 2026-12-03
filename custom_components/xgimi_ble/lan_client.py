"""极米投影仪局域网客户端（TCP 13145 + 旧版 UDP 遥控 16735）。

协议来自 APK 反编译：
- com/xgimi/control/connect/protocol/ProtocolFactory.java
  帧头 = FF FF E0 4A（魔数 -8118 的大端表示）+ 4 字节大端长度 + JSON body
- com/xgimi/control/connect/protocol/TCPProtocol.java
  socket 连 ip:13145，写帧
- com/xgimi/control/bean/key/GMKeyTcpCommandFactory.java
  按键 = {"action":50036,"commonCmd":{"type":"inst","action":"3","code":"N"}}
  action: 1=按下 2=抬起 3=按下并抬起
  code: 1 左 2 右 3 上 4 下 5 确定 6 返回 7 菜单 8 主页 9 音量+ 10 音量-
        11 关机菜单 12 长按菜单 13 直接关机 14 左对焦 15 右对焦 131 F1
- com/xgimi/control/bean/key/Consants.java + ConnectManagerV2.sendKeyCommand
  老设备走 UDP 16735，明文 "KEYPRESSES:116" / "KEYSTATUS:..."
- VcontrolCmd：心跳 10002、鉴权 50001、连接/配对 10000
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant

from .ble_client import XGimiBleError
from .const import (
    KEY_CODES,
    KEY_TCP_CODES,
    KEY_UDP_CODES,
    LAN_DEFAULT_PORT,
    LAN_UDP_KEY_PORT,
)

_LOGGER = logging.getLogger(__name__)

HEADER_MAGIC = b"\xff\xff\xe0\x4a"
HEADER_LEN = 8  # 魔数 4 + 长度 4

# BLE 键值 → 按键名（KEY_CODES 的反表），用来查 TCP / UDP 的码表
CODE_TO_NAME: dict[int, str] = {v: k for k, v in KEY_CODES.items()}

ACTION_KEY_PRESS = 50036  # 按键
ACTION_HEARTBEAT = 10002  # 心跳
ACTION_SEND_AUTH = 50001  # 鉴权
ACTION_MATCH_DEVICE = 10000  # 配对请求


def encode_frame(body: bytes) -> bytes:
    """帧 = FF FF E0 4A + 大端长度 + body。"""
    return HEADER_MAGIC + len(body).to_bytes(4, "big") + body


def decode_frames(buffer: bytearray) -> list[bytes]:
    """从缓冲区里切出完整帧的 body，剩下的留在 buffer 里。"""
    bodies: list[bytes] = []
    while True:
        start = buffer.find(HEADER_MAGIC)
        if start < 0:
            # 全是垃圾就清空，保留可能的半个魔数
            if len(buffer) > 3:
                del buffer[:-3]
            break
        if start:
            del buffer[:start]
        if len(buffer) < HEADER_LEN:
            break
        length = int.from_bytes(buffer[4:8], "big")
        if length <= 0 or length > 1_000_000:
            del buffer[:4]
            continue
        if len(buffer) < HEADER_LEN + length:
            break
        bodies.append(bytes(buffer[HEADER_LEN : HEADER_LEN + length]))
        del buffer[: HEADER_LEN + length]
    return bodies


def key_press_payload(code: str, action: str = "3") -> dict[str, Any]:
    """单次按键（按下并抬起）。"""
    return {
        "action": ACTION_KEY_PRESS,
        "commonCmd": {"type": "inst", "action": action, "code": str(code)},
    }


class XGimiLanClient:
    """TCP 长连接 + UDP 兜底，接口与 BLE 客户端保持一致。"""

    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        port: int = LAN_DEFAULT_PORT,
        auth_code: str | None = None,
        name: str = "",
    ) -> None:
        self.hass = hass
        self.host = host
        self.port = int(port or LAN_DEFAULT_PORT)
        self.auth_code = (auth_code or "").strip() or None
        self.name = name

        self.connected = False
        self.last_key: int | None = None
        self.last_notification: Any = None
        self.last_reply: dict[str, Any] = {}
        self.error: str | None = None
        self._last_ok: float = 0.0

        # 解析后的设备状态（50022 的设备信息 + 50023 的状态表）
        self.device_info: dict[str, Any] = {}
        self.state_values: dict[str, Any] = {}
        # 50022 功能树解析出的可选枚举：父 key → {设备值: 中文名}
        self.feature_options: dict[str, dict[str, str]] = {}
        self.last_action: int | None = None
        self.last_action_at: float = 0.0

        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._recv_task: asyncio.Task | None = None
        self._listeners: list = []
        self._lock = asyncio.Lock()
        self._udp_transport: Any = None

    # ------------------------------------------------------------ 监听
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
                _LOGGER.exception("局域网状态回调异常")

    # ------------------------------------------------------------ 状态
    @property
    def rssi(self) -> int | None:
        """局域网拿不到信号强度。"""
        return None

    @property
    def in_range(self) -> bool:
        """最近 60 秒内通讯成功即视为在线。"""
        return self.connected or (time.monotonic() - self._last_ok) < 60

    # ------------------------------------------------------------ 连接
    async def async_connect(self, hold_seconds: float | None = None) -> None:
        async with self._lock:
            if self._writer is not None and not self._writer.is_closing():
                self.connected = True
                return
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=5
                )
            except (OSError, asyncio.TimeoutError) as err:
                self.connected = False
                self.error = f"{self.host}:{self.port} 连接失败: {err}"
                self._notify_listeners()
                raise XGimiBleError(self.error) from err

            self.connected = True
            self.error = None
            self._last_ok = time.monotonic()
            self._recv_task = asyncio.create_task(self._async_recv())
            _LOGGER.debug("已建立局域网连接 %s:%s", self.host, self.port)

            if self.auth_code:
                await self._async_send_json(
                    {
                        "action": ACTION_MATCH_DEVICE,
                        "msgid": "1",
                        "appid": "1",
                        "authCode": {
                            "ip": self.host,
                            "authState": 0,
                            "phoneName": "HomeAssistant",
                            "authCode": self.auth_code,
                        },
                    }
                )
                await self._async_send_json(
                    {
                        "action": ACTION_SEND_AUTH,
                        "msgid": "1",
                        "appid": "1",
                        "authCode": {
                            "ip": self.host,
                            "authState": 0,
                            "phoneName": "HomeAssistant",
                            "authCode": self.auth_code,
                        },
                    }
                )
            self._notify_listeners()

    async def async_disconnect(self) -> None:
        async with self._lock:
            await self._async_close()
            self.connected = False
            self._notify_listeners()

    async def _async_close(self) -> None:
        if self._recv_task is not None:
            self._recv_task.cancel()
            self._recv_task = None
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except (OSError, RuntimeError):
                pass
            self._writer = None
        self._reader = None

    async def _async_recv(self) -> None:
        """读帧；设备心跳回复也算在线证据。"""
        buffer = bytearray()
        assert self._reader is not None
        try:
            while True:
                chunk = await self._reader.read(4096)
                if not chunk:
                    break
                self._last_ok = time.monotonic()
                buffer.extend(chunk)
                for body in decode_frames(buffer):
                    self._handle_frame(body)
        except asyncio.CancelledError:
            raise
        except (OSError, ValueError) as err:
            self.error = f"局域网读取中断: {err}"
            _LOGGER.debug("局域网连接中断 %s", err)
        finally:
            self.connected = False
            self._notify_listeners()

    def _handle_frame(self, body: bytes) -> None:
        try:
            payload = json.loads(body.decode("utf-8", "ignore"))
        except ValueError:
            _LOGGER.debug("收到非 JSON 帧: %r", body[:80])
            return
        if isinstance(payload, dict):
            action = payload.get("action")
            self.last_notification = action if action is not None else payload
            self.last_reply = payload
            if action is not None:
                self.last_action = action
                self.last_action_at = time.monotonic()
                self._parse_device_state(action, payload)
            # 回包里带 state 的指令（50022/50023/50024）额外记一份
            if payload.get("state") is not None or payload.get("data") is not None:
                self.last_reply = {**self.last_reply, **payload}
            _LOGGER.debug("局域网回包: %s", payload)
        self._notify_listeners()

    def _parse_device_state(self, action: int, payload: dict[str, Any]) -> None:
        """把 50022（设备信息）和 50023（状态表）摊平成可检索的字典。

        50022 → deviceFunctionsInfo.detail（currentVolume / maxVolume / pictureMode / current3DFormat…）
        50023 → deviceStateInfo.state[] 里每项 {key, value}，value 常是 JSON 字符串
        """
        if action == 50022:
            detail = ((payload.get("deviceFunctionsInfo") or {}).get("detail")) or {}
            if isinstance(detail, dict):
                self.device_info = {k: v for k, v in detail.items() if not isinstance(v, (dict, list))}
            self._parse_feature_options(payload)
        elif action == 50024:
            detail = payload.get("featureDetailInfo") or {}
            if isinstance(detail, dict):
                key = detail.get("key")
                if isinstance(key, str) and key:
                    value = detail.get("value")
                    if value == "" or value is None:
                        # lightMode 这类取当前选项的项，值放在 curChildItem 里
                        value = detail.get("curChildItem")
                    if isinstance(value, str):
                        text = value.strip()
                        if text.replace(".", "", 1).lstrip("-").isdigit():
                            try:
                                value = int(float(text))
                            except ValueError:
                                pass
                    self.state_values[key] = value
            info = payload.get("deviceStateInfo") or {}
            items = info.get("state") or []
            if isinstance(items, list):
                values: dict[str, Any] = {}
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    key = item.get("key")
                    if not isinstance(key, str):
                        continue
                    value = item.get("value")
                    if isinstance(value, str):
                        text = value.strip()
                        if text[:1] in "[{":
                            try:
                                value = json.loads(text)
                            except ValueError:
                                pass
                        elif text.replace(".", "", 1).lstrip("-").isdigit():
                            try:
                                value = int(float(text))
                            except ValueError:
                                pass
                        elif text in ("True", "true", "False", "false"):
                            value = text.lower() == "true"
                    values[key] = value
                self.state_values.update(values)

    def _parse_feature_options(self, payload: dict[str, Any]) -> None:
        """从 50022 功能树抽出「父功能 → 可选项 {设备值: 中文名}」。

        例：imageMode 下挂 imageModeMovie(value=1,name=观影)、imageModeGame(4,游戏)…
        只收 value 非空且带 name 的子项；value 为空的子项是下一层容器。
        """
        roots = (payload.get("deviceFunctionsInfo") or {}).get("hard") or []
        found: dict[str, dict[str, str]] = {}

        def collect(node: Any) -> None:
            if isinstance(node, dict):
                key = node.get("key")
                children = node.get("category")
                if isinstance(key, str) and isinstance(children, list) and children:
                    options: dict[str, str] = {}
                    for child in children:
                        if not isinstance(child, dict):
                            continue
                        value = child.get("value")
                        label = child.get("name")
                        if not isinstance(value, str) or value == "":
                            continue
                        if not isinstance(label, str) or not label:
                            continue
                        if "=" in value or "&" in value:
                            continue  # "1=10"/"15&30" 是范围，不是枚举
                        options[value] = label
                    if options:
                        found[key] = options
                for item in node.values():
                    collect(item)
            elif isinstance(node, list):
                for item in node:
                    collect(item)

        collect(roots)
        if found:
            self.feature_options = found

    @property
    def merged_state(self) -> dict[str, Any]:
        """设备信息 + 状态表合并，供实体取值。"""
        return {**self.device_info, **self.state_values}

    def state_value(self, *keys: str) -> Any:
        """按键名取值，大小写不敏感。"""
        data = self.merged_state
        for key in keys:
            if key in data:
                return data[key]
        lowered = {k.lower(): v for k, v in data.items()}
        for key in keys:
            if key.lower() in lowered:
                return lowered[key.lower()]
        return None

    # ------------------------------------------------------------ 发送
    async def _async_send_json(self, payload: dict[str, Any]) -> None:
        if self._writer is None or self._writer.is_closing():
            raise XGimiBleError("局域网尚未连接")
        body = json.dumps(payload, separators=(",", ":")).encode()
        self._writer.write(encode_frame(body))
        await self._writer.drain()
        self._last_ok = time.monotonic()

    async def _async_send_udp_legacy(self, text: str) -> None:
        """老设备：UDP 16735 明文按键。"""
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol,
            remote_addr=(self.host, LAN_UDP_KEY_PORT),
        )
        try:
            transport.sendto(text.encode())
        finally:
            transport.close()

    async def async_send_key(self, code: int, keep_alive: float = 8.0) -> None:
        name = CODE_TO_NAME.get(int(code))
        tcp_code = KEY_TCP_CODES.get(name) if name else None
        udp_text = KEY_UDP_CODES.get(name) if name else None
        if tcp_code is None and udp_text is None:
            raise XGimiBleError(f"局域网通道不支持该按键值: {code}")

        if not self.connected or self._writer is None:
            await self.async_connect(hold_seconds=keep_alive)

        try:
            if tcp_code is not None:
                await self._async_send_json(key_press_payload(tcp_code))
            elif udp_text is not None:
                await self._async_send_udp_legacy(udp_text)
        except (OSError, XGimiBleError) as err:
            self.connected = False
            self.error = str(err)
            self._notify_listeners()
            raise XGimiBleError(str(err)) from err

        self.last_key = int(code)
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

    async def async_send_payload(self, payload: dict[str, Any]) -> None:
        """发送任意 VcontrolCmd（自动补 msgid）。"""
        if not self.connected or self._writer is None:
            await self.async_connect()
        payload.setdefault("msgid", "70002")
        try:
            await self._async_send_json(payload)
        except (OSError, XGimiBleError) as err:
            self.connected = False
            self.error = str(err)
            self._notify_listeners()
            raise XGimiBleError(str(err)) from err
        self.last_notification = payload.get("action")
        self._notify_listeners()

    async def async_send_command(self, name: str, value: Any = None) -> None:
        """按指令名下发（音量/亮度/图像模式/重启/截图…）。"""
        from .lan_commands import build

        await self.async_send_payload(build(name, value))

    async def async_get_state(self) -> dict[str, Any]:
        """查询设备能力(50022)、状态(50023) 与关键功能项(50024)。"""
        await self.async_send_command("device_feature")
        await asyncio.sleep(0.3)
        await self.async_send_command("device_state")
        await asyncio.sleep(0.5)
        for key in ("pictureLight", "imageMode", "soundEffect", "3d", "lightMode"):
            try:
                await self.async_send_command("feature_state", key)
            except XGimiBleError:
                _LOGGER.debug("查询功能项 %s 失败", key)
            await asyncio.sleep(0.2)
        await asyncio.sleep(0.4)
        return self.merged_state

    async def async_heartbeat(self) -> None:
        """30 秒心跳，保持投影仪侧会话不超时。"""
        if not self.connected:
            return
        try:
            await self._async_send_json(
                {
                    "action": ACTION_HEARTBEAT,
                    "msgid": "2",
                    "controlCmd": {"mode": 30, "type": 0, "time": 0},
                }
            )
        except (OSError, XGimiBleError) as err:
            _LOGGER.debug("局域网心跳失败: %s", err)
            self.connected = False
            self._notify_listeners()
