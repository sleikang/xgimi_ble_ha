"""局域网指令表：把 App 里 `VcontrolCmd` 的构造复刻成可复用的 payload 生成器。

来源：
- com/xgimi/control/bean/vcontrol/VcontrolCmd.java（action 常量）
- com/xgimi/control/connect/DeviceProxy.java（每条指令的 JSON 组装）
- com/xgimi/control/manager/ToolManager.java（commonCmd 的键名与取值方式）
"""

from __future__ import annotations

from typing import Any, Callable

# 光机亮度档位上限（TV 端 LightModeManager 默认 setInfo(10, 100, 100, 100)）
BRIGHTNESS_LEVEL_MAX = 10

# ------------------------------------------------------------ 无参数指令
# action → (中文名, 说明)
SIMPLE_COMMANDS: dict[str, tuple[int, str, str]] = {
    "mute": (50012, "静音切换", "切换静音状态"),
    "music_mode": (50004, "音乐模式", "进入音乐/音箱模式"),
    "exit_music_mode": (50013, "退出音乐模式", "回到投影界面"),
    "close_optical": (50015, "关闭光机", "只关画面不关机"),
    "dormant": (50021, "休眠", "进入休眠，需蓝牙广播唤醒"),
    "reboot": (50029, "重启", "重启投影仪"),
    "keystone": (50005, "一键梯形校正", "自动梯形校正"),
    "auto_keystone": (50028, "自动梯形校正", "App 里的「自动校正」"),
    "auto_focus": (46000, "自动对焦", "TV 端 MobileControl case 46000 → MiddlewareManager.autoFocus()"),
    "upgrade_ui": (50030, "升级界面", "打开系统升级界面"),
    "device_state": (50023, "查询设备状态", "设备回包带音量/模式等"),
    "device_feature": (50022, "查询设备能力", "回包是功能清单"),
    "device_feature_default": (50024, "查询功能状态（空 key）", "50024 必须带 commonCmd.key，否则回包 value 为空"),
    "get_light": (50040, "查询 CP02 灯状态", "仅带 CP02 光机的机型"),
}

# ------------------------------------------------------------ 带参数指令
# name → (action, commonCmd 的键)
PARAM_COMMANDS: dict[str, tuple[int, str]] = {
    "volume": (50009, "volume"),  # 0-100（50022 回包里的 currentVolume/maxVolume）
    "feature_state": (50024, "key"),  # 查询单个功能当前值，例如 pictureLight / lightMode
    "brightness_mode": (50016, "mode"),  # 光源（亮度/色彩）模式
    "image_mode": (50025, "mode"),  # 图像模式
    "sound_mode": (50014, "mode"),  # 声音模式
    "projection_mode": (50006, "mode"),  # 正装/倒装/背投
    "3d_mode": (50026, "mode"),  # 3D 模式
    "color_temp_red": (50018, "mode"),
    "color_temp_green": (50019, "mode"),
    "color_temp_blue": (50020, "mode"),
    "zoom": (50008, "zoom"),  # 光学变焦
}


def simple_payload(name: str) -> dict[str, Any]:
    """无参数指令。"""
    action = SIMPLE_COMMANDS[name][0]
    return {"action": action, "msgid": "70002"}


def param_payload(name: str, value: Any) -> dict[str, Any]:
    """带参数指令，值统一按字符串下发（App 也是 String.valueOf）。"""
    action, key = PARAM_COMMANDS[name]
    return {"action": action, "msgid": "70002", "commonCmd": {key: str(value)}}


# ------------------------------------------------------------ 20000 系列（controlCmd）
def control_payload(
    mode: int,
    type_: int = 0,
    time: int = 0,
    data: str | None = None,
    zoomfocus: dict[str, int] | None = None,
) -> dict[str, Any]:
    """`new VcontrolCmd(20000, "2", ..., new ControlCmd(...))`。"""
    cmd: dict[str, Any] = {"mode": mode, "type": type_, "time": time, "delayTime": 0}
    if data is not None:
        cmd["data"] = data
    if zoomfocus is not None:
        cmd["zoomfocus"] = zoomfocus
    return {"action": 20000, "msgid": "2", "controlCmd": cmd}


def screenshot_payload(delay: int = 0) -> dict[str, Any]:
    return control_payload(9, 1, delay)


def clean_cache_payload() -> dict[str, Any]:
    return control_payload(9, 2)


def app_list_payload() -> dict[str, Any]:
    return control_payload(7, 3, 0)


def text_input_payload(text: str) -> dict[str, Any]:
    return control_payload(9, 3, 0, data=text)


def voice_payload(cmd: str) -> dict[str, Any]:
    return control_payload(5, 0, 0, data=cmd)


def smooth_focus_payload(value: int) -> dict[str, Any]:
    value = max(0, min(100, int(value)))
    return control_payload(2, 1, 0, zoomfocus={"mode": 1, "value": value})


def zoom_ui_payload(value: Any = None) -> dict[str, Any]:
    """变焦/缩放界面：action 50031 + `commonCmd.open`。

    证据：TV 端 `MobileControl.dealOpenZoom` 读 `commonCmd["open"]`，
    空字符串或缺失时直接 `getDealCmdStatus(false, ...)` 什么都不做 —— 这就是原来
    「变焦界面」按钮点了没反应的原因。非 "0" 走 `Settings://…/picture/zoom`，
    "0" 走 `…/picture/zoom_hide`（打开后再点一次即可收起）。
    """
    open_flag = "0" if str(value) == "0" else "1"
    return {"action": 50031, "msgid": "70002", "commonCmd": {"open": open_flag}}


def power_off_delay_payload(seconds: int) -> dict[str, Any]:
    """定时关机：ControlCmd(6, 3, time)。"""
    return control_payload(6, 3, max(0, int(seconds)))


def power_option_payload(option: int) -> dict[str, Any]:
    """ControlCmd(6, option)：0/1/2 为关机选项，4 为开机。"""
    return control_payload(6, int(option))


def brightness_payload(value: int) -> dict[str, Any]:
    """光机亮度百分比（0-100）：换算成 1-10 档，action 47000 + `controlCmd.type`。

    证据（TV 端 `com.xgimi.mobileinteraction.control.MobileControl`）：
    `case 47000 -> adjustBrightness(Integer.valueOf(controlCmd.type).toString())`
    → `MiddlewareManager.adjustBrightness(byte)` → `GmDisplayManager.setDlpLumensLevel(byte)`，
    即 DLP 光源亮度档位（`LightModeManager` 里默认 `setInfo(10, 100, 100, 100)`，
    说明档位上限是 10，App 的「亮度 100%」就是 10/10）。

    注意 ControlCmd(4, x) 走的是 `CallBackCenter.getModePlaySetting` → `setImageMode(x)`，
    那是「图像模式/色彩模式」的选择项，且只在播放视频时生效 —— 原来的滑杆其实一直在切图像模式。
    """
    percent = max(0, min(100, int(float(value))))
    level = int(round(percent / (100 / BRIGHTNESS_LEVEL_MAX)))
    level = max(1, min(BRIGHTNESS_LEVEL_MAX, level))
    return {
        "action": 47000,
        "msgid": "2",
        "controlCmd": {"mode": 0, "type": level, "time": 0, "delayTime": 0},
    }


def open_app_payload(package: str, params: list | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": 70002,
        "msgid": "70002",
        "packageName": package,
    }
    if params:
        payload["params"] = params
    return payload


# ------------------------------------------------------------ 统一入口
def build(name: str, value: Any = None) -> dict[str, Any]:
    """按名字构造 payload；名字不存在时抛 KeyError。"""
    if name in SIMPLE_COMMANDS and name not in PARAM_COMMANDS:
        return simple_payload(name)
    if name in PARAM_COMMANDS:
        if value is None:
            raise ValueError(f"{name} 需要 value 参数")
        return param_payload(name, value)
    if name in SPECIAL:
        return SPECIAL[name](value)
    raise KeyError(name)


SPECIAL: dict[str, Callable[[Any], dict[str, Any]]] = {
    "zoom_ui": lambda v: zoom_ui_payload(v),
    "brightness": lambda v: brightness_payload(int(v)),
    "screenshot": lambda v: screenshot_payload(int(v or 0)),
    "clean_cache": lambda v: clean_cache_payload(),
    "app_list": lambda v: app_list_payload(),
    "text": lambda v: text_input_payload(str(v)),
    "voice": lambda v: voice_payload(str(v)),
    "smooth_focus": lambda v: smooth_focus_payload(int(v)),
    "power_off_delay": lambda v: power_off_delay_payload(int(v)),
    "power_option": lambda v: power_option_payload(int(v)),
    "open_app": lambda v: open_app_payload(str(v)),
}

# 全部可用的指令名（给服务校验与文档用）
ALL_COMMANDS: tuple[str, ...] = tuple(
    sorted({*SIMPLE_COMMANDS, *PARAM_COMMANDS, *SPECIAL})
)
