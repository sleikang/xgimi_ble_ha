"""极米账号（云端）接口 —— 复刻 APK 的签名与请求格式。

逆向要点（详见 docs/极米蓝牙协议逆向.md）
  * 接口地址来自 com.xgimi.api.ApiConfig.getBaseUrlMap() 的 production 分支
    - HOST_MOBILE     https://mobile-api.xgimi.com   （默认 baseUrl）
    - HOST_SUPER_APP  https://superapp.xgimi.com     （带 @Headers 的接口）
  * 所有 POST 在 ApiConfigCall 里都会被重写成 JSON 请求体（不是表单！）
  * 请求头额外带 channel=superApp、platform=android
  * 签名 ApiUtils.md5sign：
        md5( 按 key 升序拼接的 "k=v&..." + "9y$B&E)H@McQeThW" )
    参与签名的参数 = 请求体字段 + timestamp（毫秒）。
    结果写入请求头 timestamp / sign；SignType:disable 的接口跳过签名。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant

from .const import (
    API_DEVICE_EXTRA,
    API_DEVICE_LIST,
    API_LOGIN_SMS,
    API_SEND_SMS,
    API_SHARED_DEVICE_LIST,
    HOST_MOBILE,
    HOST_SUPER_APP,
)

_LOGGER = logging.getLogger(__name__)

# com.xgimi.api.ApiUtils
SIGN_KEY = "9y$B&E)H@McQeThW"
# APK 版本（apktool.yml versionName），仅作为普通请求头，不影响功能
APP_VERSION = "4.10.33"
# 极米成功码：字符串 "ok"（实测）、"success"，或数字 0 / 200
_OK_CODES = {"none", "0", "200", "ok", "success"}


class XGimiCloudError(Exception):
    """云端调用失败（带服务端返回的原因）。"""


# ---------------------------------------------------------------- 公共工具
def _device_id() -> str:
    """APK 用 UUID（去掉横线）作为 deviceId，随机即可。"""
    return uuid.uuid4().hex


def _sign_value(value: Any) -> str:
    """APK 的 sortKey：嵌套 Map/List 先用 Gson 序列化成 JSON 再参与拼接。"""
    if isinstance(value, (dict, list, bool)) or value is None:
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def sign_params(params: dict[str, Any]) -> tuple[str, str]:
    """返回 (timestamp, sign)。

    注意数组参数（如 listDeviceExtraInfo 的 serialNos）必须按 Gson 的紧凑 JSON
    参与签名，用 Python 的 str(list) 会得到 `['x']` 而服务端要 `["x"]` → InvalidSign。
    """
    ts = str(int(time.time() * 1000))
    merged = {**params, "timestamp": ts}
    query = "".join(f"{k}={_sign_value(merged[k])}&" for k in sorted(merged))
    sign = hashlib.md5((query + SIGN_KEY).encode("utf-8")).hexdigest()
    return ts, sign


def _headers(token: str | None = None, open_id: str | None = None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "channel": "superApp",
        "platform": "android",
        "appVersion": APP_VERSION,
        "model": "XGIMI",
        "brand": "XGIMI",
        "language": "zh",
        "system": "Android 13",
        "version": "33",
        "SDKVersion": "33",
        "pixelRatio": "1.0",
        "deviceId": _device_id(),
        "User-Agent": "okhttp/4.9.2",
    }
    if token:
        headers["token"] = token
        headers["accessToken"] = token
    if open_id:
        headers["openId"] = open_id
    return headers


async def _post_json(
    hass: HomeAssistant,
    url: str,
    body: dict[str, Any],
    token: str | None = None,
    open_id: str | None = None,
    *,
    sign: bool = True,
) -> Any:
    """按 APK 的方式发 JSON POST，并校验 code/data。"""
    headers = _headers(token, open_id)
    if sign:
        ts, sig = sign_params(body)
        headers["timestamp"] = ts
        headers["sign"] = sig

    async with aiohttp.ClientSession() as session:
        async with session.post(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            text = await resp.text()
            status = resp.status

    _LOGGER.debug("POST %s → HTTP %s %s", url, status, text[:300])

    try:
        payload = json.loads(text)
    except ValueError:
        if status >= 400:
            raise XGimiCloudError(f"HTTP {status}: {text[:160]}") from None
        raise XGimiCloudError(f"响应不是 JSON: {text[:120]}") from None

    # 极米的业务失败也用 HTTP 500 返回，形如
    #   {"code":"InternalError","message":"发送账户格式不合法","data":{}}
    # 成功则是 {"code":"ok","message":"ok","data":{}}，所以 "ok"/"success" 也算成功
    code = payload.get("code") if isinstance(payload, dict) else None
    if str(code).lower() not in _OK_CODES:
        message = (
            payload.get("message")
            or payload.get("msg")
            or payload.get("errorMsg")
            or f"错误码 {code}"
        )
        raise XGimiCloudError(str(message))
    if status >= 400:
        raise XGimiCloudError(f"HTTP {status}: {text[:160]}")
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def _dig(node: Any, keys: tuple[str, ...]) -> Any:
    """在嵌套结构里按 key 找第一个非空值。"""
    if isinstance(node, dict):
        for key in keys:
            value = node.get(key)
            if value not in (None, "", 0):
                return value
        for value in node.values():
            found = _dig(value, keys)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _dig(item, keys)
            if found is not None:
                return found
    return None


# ---------------------------------------------------------------- 对外接口
async def async_send_sms(hass: HomeAssistant, phone: str, sms_type: int = 2) -> None:
    """发送登录验证码（type: 1=注册, 2=登录）。"""
    await _post_json(
        hass,
        f"{HOST_MOBILE}{API_SEND_SMS}",
        {"mobile": phone, "type": sms_type},
    )


async def async_login_sms(
    hass: HomeAssistant, phone: str, code: str
) -> dict[str, str | None]:
    """短信验证码登录，返回 openId / token / accessToken / 昵称。"""
    data = await _post_json(
        hass,
        f"{HOST_SUPER_APP}{API_LOGIN_SMS}",
        {"mobile": phone, "code": code},
    )
    token = _dig(data, ("token",))
    open_id = _dig(data, ("openId", "openid"))
    access_token = _dig(data, ("accessToken", "access_token"))
    if not open_id:
        # 登录返回结构是 {token, user:{openId, accessToken...}}
        user = data.get("user") if isinstance(data, dict) else None
        if isinstance(user, dict):
            open_id = user.get("openId") or user.get("openid")
            access_token = access_token or user.get("accessToken")
    if not token and not access_token:
        raise XGimiCloudError("登录响应里没有 token，接口可能已变更")
    _LOGGER.debug("极米账号登录成功 openId=%s", open_id)
    return {
        "open_id": str(open_id) if open_id else None,
        "token": str(token) if token else str(access_token),
        "access_token": str(access_token) if access_token else str(token),
        "nickname": _dig(data, ("nickName", "nickname", "userName")),
    }


async def async_device_list(
    hass: HomeAssistant, open_id: str | None, token: str
) -> list[dict[str, Any]]:
    """自己名下的设备（app/v4/device/new/list）。

    注意：`ApiService.getBindProductList` 的 header 是 `accessToken`，要传
    `LoginModel.user.access.accessToken`（272 字符加密串），不是登录返回的 JWT `token`
    ——用 JWT 请求会被服务端判成 `InternalError`。
    返回体是 {"code":"ok","data":{"data":[...],"paginator":{...}}}，没绑设备时是空数组。
    """
    data = await _post_json(
        hass,
        f"{HOST_MOBILE}{API_DEVICE_LIST}",
        {"currentPage": 1, "pageSize": 20},
        token=token,
        open_id=open_id,
    )
    return _as_device_list(data)


async def async_shared_device_list(
    hass: HomeAssistant, open_id: str | None, token: str
) -> list[dict[str, Any]]:
    """家人共享给该账号的设备（app/v4/device/pageQuerySharedDevice）。

    关键：很多账号的投影仪是「共享」进来的，不在 new/list 里，只看 new/list 会
    误判成 0 台设备（实测账号就是这种情况）。返回项字段：recordId / sn /
    productSn / productName / productName / xgimiProductName / itemCode。
    """
    data = await _post_json(
        hass,
        f"{HOST_MOBILE}{API_SHARED_DEVICE_LIST}",
        {"currentPage": 1, "pageSize": 20},
        token=token,
        open_id=open_id,
    )
    return _as_device_list(data)


async def async_device_extra_info(
    hass: HomeAssistant, open_id: str | None, token: str, sns: list[str]
) -> dict[str, dict[str, Any]]:
    """按 SN 拉设备运行信息，**这是唯一能拿到蓝牙 MAC 的接口**。

    返回体：{"RHA6M2BAAYGY": {"bluetoothMacAddress": "60:1D:9D:4A:A7:24",
      "bluetoothName": "RS Pro 2", "intranetIp": "192.168.31.166", "isOnline": false,
      "features": "{\\"isTcp\\":true,\\"port\\":13145}" ...}}
    注意 body 是 `{"serialNos": [...]}`，数组参数参与签名时必须用紧凑 JSON，
    否则服务端返回 InvalidSign。
    """
    if not sns:
        return {}
    data = await _post_json(
        hass,
        f"{HOST_MOBILE}{API_DEVICE_EXTRA}",
        {"serialNos": sns[:32]},
        token=token,
        open_id=open_id,
    )
    return data if isinstance(data, dict) else {}


def _as_device_list(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        data = data.get("data", data.get("list", []))
    if not isinstance(data, list):
        _LOGGER.debug("设备列表结构异常: %s", type(data))
        return []
    return [item for item in data if isinstance(item, dict)]


def normalize_mac(item: dict[str, Any]) -> str | None:
    """从设备条目里取蓝牙 MAC（new/list 没有，extraInfo 里叫 bluetoothMacAddress）。"""
    for key in (
        "bluetoothMacAddress",
        "btMac",
        "bluetoothMac",
        "bleMac",
        "deviceMac",
        "mac",
    ):
        value = item.get(key)
        if isinstance(value, str) and len(value.replace(":", "").replace("-", "")) == 12:
            return format_mac(value)
    return None


def merged_devices(
    owned: list[dict[str, Any]], shared: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """合并名下 + 共享设备，按 sn 去重。"""
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in [*owned, *shared]:
        sn = str(item.get("sn") or item.get("productSn") or "")
        if sn and sn in seen:
            continue
        seen.add(sn)
        result.append(item)
    return result


def device_label(item: dict[str, Any]) -> str:
    name = item.get("productName") or item.get("deviceName") or "极米设备"
    sn = item.get("sn") or item.get("productSn") or ""
    return f"{name}（{sn}）" if sn else str(name)


def format_mac(value: str) -> str:
    raw = value.replace(":", "").replace("-", "").upper()
    return ":".join(raw[i : i + 2] for i in range(0, 12, 2))
