"""极米遥控器实体。

存在的意义是把按键暴露成标准的 ``remote.send_command``，这样第三方遥控卡片
（例如 thecodingdad/grid-remote-card 的内置预设）可以直接绑定，无需手写每个按钮。
"""

from __future__ import annotations

import logging
import re

from homeassistant.components.remote import RemoteEntity, RemoteEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble_client import XGimiBleError
from .const import CONF_WAKE_SERVICE, CONF_WAKE_SERVICE_DATA, KEY_CODES
from .entity import XGimiBaseEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([XGimiRemote(entry)])


# 卡片 / 电视类预设常用的命令名 → 本机按键
# 覆盖 LG(webostv)、通用 Android TV（KEY_*、DPAD_*）、Harmony（DirectionUp 等）几套命名
_COMMAND_ALIASES: dict[str, str] = {
    # 方向
    "up": "up",
    "dpad_up": "up",
    "directionup": "up",
    "direction_up": "up",
    "key_up": "up",
    "arrow_up": "up",
    "down": "down",
    "dpad_down": "down",
    "directiondown": "down",
    "direction_down": "down",
    "key_down": "down",
    "arrow_down": "down",
    "left": "left",
    "dpad_left": "left",
    "directionleft": "left",
    "direction_left": "left",
    "key_left": "left",
    "arrow_left": "left",
    "right": "right",
    "dpad_right": "right",
    "directionright": "right",
    "direction_right": "right",
    "key_right": "right",
    "arrow_right": "right",
    # 确定
    "ok": "ok",
    "okay": "ok",
    "enter": "ok",
    "select": "ok",
    "confirm": "ok",
    "center": "ok",
    "centre": "ok",
    "dpad_center": "ok",
    "dpad_middle": "ok",
    "key_enter": "ok",
    # 主页 / 返回 / 菜单
    "home": "home",
    "key_home": "home",
    "back": "back",
    "return": "back",
    "key_return": "back",
    "key_back": "back",
    "menu": "menu",
    "key_menu": "menu",
    "actionmenu": "menu",
    "action_menu": "menu",
    "top_menu": "menu",
    "settings": "menu",
    "key_settings": "menu",
    "guide": "menu",
    "key_guide": "menu",
    # 电源
    "power": "power",
    "poweroff": "power",
    "power_off": "power",
    "poweron": "power",
    "power_on": "power",
    "powertoggle": "power",
    "toggle": "power",
    "key_power": "power",
    # 音量
    "volume_up": "volume_up",
    "volup": "volume_up",
    "vol_up": "volume_up",
    "key_volup": "volume_up",
    "key_volume_up": "volume_up",
    "volume_down": "volume_down",
    "voldown": "volume_down",
    "vol_down": "volume_down",
    "key_voldown": "volume_down",
    "key_volume_down": "volume_down",
    "mute": "mute",
    "key_mute": "mute",
    "volume_mute": "mute",
    # 播放控制：本机只有方向键，就近映射
    "play": "ok",
    "pause": "ok",
    "play_pause": "ok",
    "playpause": "ok",
    "key_play": "ok",
    "key_playpause": "ok",
    "media_play_pause": "ok",
    "stop": "ok",
    "rewind": "left",
    "previous": "left",
    "prev": "left",
    "key_rewind": "left",
    "skip_previous": "left",
    "media_previous_track": "left",
    "fast_forward": "right",
    "ff": "right",
    "next": "right",
    "key_ff": "right",
    "skip_next": "right",
    "media_next_track": "right",
}


def _normalize(command: str) -> str:
    """统一大小写与分隔符，便于匹配各种命名风格。"""
    return re.sub(r"[^a-z0-9]+", "_", command.strip().lower()).strip("_")


class XGimiRemote(XGimiBaseEntity, RemoteEntity):
    """把按键暴露成 remote.send_command。"""

    _attr_name = "遥控器"
    _attr_icon = "mdi:remote"
    # send_command 是 remote 平台默认能力，只需声明开关机
    _attr_supported_features = (
        RemoteEntityFeature.TURN_ON | RemoteEntityFeature.TURN_OFF
    )

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "remote")
        self._protocol_hint = "蓝牙 BLE / 局域网 TCP（跟随控制协议）"

    async def async_send_command(self, command, **_kwargs) -> None:
        """支持按键名、raw:<整数>，以及各种电视预设的命令别名。"""
        for item in command:
            raw = str(item).strip()
            if raw.lower().startswith("raw:"):
                await self._async_press(int(raw.split(":", 1)[1]), raw)
                continue

            name = _normalize(raw)
            key = _COMMAND_ALIASES.get(name)
            if key is None and raw.lower() in KEY_CODES:
                key = raw.lower()

            if key is None:
                # 预设里常带数字键、彩色键、频道键，本机没有对应能力：
                # 记一条警告但不抛错，避免整张卡片一起报“执行失败”
                _LOGGER.warning("极米遥控器不支持的按键：%s（已忽略）", raw)
                continue

            await self._async_press(KEY_CODES[key], raw)

    async def _async_press(self, code: int, source: str) -> None:
        try:
            await self.client.async_send_key(code)
        except XGimiBleError as err:
            raise HomeAssistantError(f"{source} 发送失败：{err}") from err

    async def async_turn_on(self, **kwargs) -> None:
        """开机：优先走配置的开机服务（ESP32 广播），未配置则本机 BLE 广播。"""
        from .services import async_broadcast_wake

        await async_broadcast_wake(
            self.hass,
            self.entry.data["address"],
            self.entry.data.get(CONF_WAKE_SERVICE),
            self.entry.data.get(CONF_WAKE_SERVICE_DATA),
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self._async_press(KEY_CODES["power"], "power")
