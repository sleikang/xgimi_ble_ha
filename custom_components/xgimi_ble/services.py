"""集成服务：按键发送、蓝牙开机广播（可改走外部服务，例如 ESP32 广播网关）。"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er

from .ble_client import XGimiBleError, build_wake_payload
from .const import (
    CONF_WAKE_SERVICE,
    CONF_WAKE_SERVICE_DATA,
    DOMAIN,
    KEY_CODES,
)

_LOGGER = logging.getLogger(__name__)

# 外部开机服务的默认参数（与 esphome ble_advertiser 的 xgimi_wake 服务签名一致）
DEFAULT_WAKE_SERVICE_DATA: dict = {
    "duration": 20000,
    "connectable": False,
    "interval": 100,
}

SERVICE_SEND_KEY = "send_key"
SERVICE_SEND_COMMAND = "send_command"
SERVICE_GET_STATE = "get_state"
SERVICE_WAKE = "wake"
SERVICE_CONNECT = "connect"
SERVICE_DISCONNECT = "disconnect"

ATTR_ENTITY_ID = "entity_id"
ATTR_KEY = "key"
ATTR_ADDRESS = "address"
ATTR_COMMAND = "command"
ATTR_VALUE = "value"
ATTR_PAYLOAD = "payload"

SEND_KEY_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Optional(ATTR_ADDRESS): cv.string,
        vol.Required(ATTR_KEY): vol.Any(vol.In(list(KEY_CODES)), cv.string),
    }
)

SEND_COMMAND_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Optional(ATTR_ADDRESS): cv.string,
        vol.Required(ATTR_COMMAND): cv.string,
        vol.Optional(ATTR_VALUE): vol.Any(cv.string, cv.positive_int, cv.boolean),
        vol.Optional(ATTR_PAYLOAD): dict,
    }
)

ADDRESS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Optional(ATTR_ADDRESS): cv.string,
    }
)


def _runtime_targets(hass: HomeAssistant, call: ServiceCall) -> list:
    entries = list(hass.config_entries.async_entries(DOMAIN))
    address = call.data.get(ATTR_ADDRESS)
    if address:
        address = address.upper()
    entity_ids = call.data.get(ATTR_ENTITY_ID)
    if entity_ids:
        ent_reg = er.async_get(hass)
        addrs = set()
        for entity_id in entity_ids:
            entry = ent_reg.async_get(entity_id)
            if entry is None:
                continue
            addrs.add((entry.unique_id or "").split("-")[0].upper())
        entries = [e for e in entries if e.data["address"].upper() in addrs]
    elif address:
        entries = [e for e in entries if e.data["address"].upper() == address]
    return [e for e in entries if getattr(e, "runtime_data", None)]


def _run_btmgmt(ad_hex: str) -> None:
    """在 BlueZ 主机上以周边角色广播（实验性）。"""
    btmgmt = shutil.which("btmgmt")
    if not btmgmt:
        raise HomeAssistantError(
            "当前主机不具备 BLE 广播能力（未找到 btmgmt），请在集成选项里配置「开机服务」"
            "（如 esphome.esp32_c3_ble_zw_xgimi_wake）由 ESP32 广播开机: "
            f"{ad_hex}"
        )
    try:
        subprocess.run(
            [btmgmt, "add-adv", "-c", "-d", ad_hex],
            check=True,
            capture_output=True,
            timeout=10,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as err:
        raise HomeAssistantError(f"广播失败: {err}") from err


def _parse_service_name(name: str) -> tuple[str, str] | None:
    """把 "domain.service" 拆成 (domain, service)；不合法返回 None。"""
    name = (name or "").strip()
    if not name or "." not in name:
        return None
    domain, service = name.split(".", 1)
    domain = domain.strip()
    service = service.strip()
    if not domain or not service:
        return None
    return domain, service


def _build_wake_service_data(address: str, wake_data: str | dict | None) -> dict:
    """合并默认参数与用户填的 JSON。

    用户填 {} 表示“不传任何参数”，适合无参服务。
    """
    extra: dict = {}
    if isinstance(wake_data, dict):
        extra = dict(wake_data)
    elif isinstance(wake_data, str) and wake_data.strip():
        try:
            parsed = json.loads(wake_data)
        except ValueError as err:
            raise HomeAssistantError(f"开机服务参数不是合法 JSON: {err}") from err
        if not isinstance(parsed, dict):
            raise HomeAssistantError("开机服务参数必须是 JSON 对象，如 {\"mac\": \"...\"}")
        extra = parsed
        if extra == {}:
            return {}

    data = {**DEFAULT_WAKE_SERVICE_DATA, "mac": address}
    data.update(extra)
    return data


async def async_broadcast_wake(
    hass: HomeAssistant,
    address: str,
    wake_service: str | dict | None = None,
    wake_data: str | dict | None = None,
) -> str:
    """发送蓝牙开机广播报文。

    配置了「开机服务」时优先调用该 HA 服务（通常是 ESP32 广播网关），
    调用失败或未配置则回落本机 BLE 广播（btmgmt，仅 BlueZ 主机可用）。

    返回实际使用的方式: "service" / "local"。
    """
    # 兼容旧调用：第二个位置参数可能是整条 entry.data
    if isinstance(wake_service, dict) and wake_data is None:
        entry_data = wake_service
        wake_service = entry_data.get(CONF_WAKE_SERVICE)
        wake_data = entry_data.get(CONF_WAKE_SERVICE_DATA)

    target = _parse_service_name(wake_service or "")
    service_error: Exception | None = None
    if target is not None:
        data = _build_wake_service_data(address, wake_data)
        try:
            await hass.services.async_call(
                target[0], target[1], data, blocking=True
            )
            _LOGGER.info("开机服务 %s.%s 调用成功（%s）", target[0], target[1], data)
            return "service"
        except Exception as err:  # noqa: BLE001 服务不存在/参数不符/设备离线都走这里
            service_error = err
            _LOGGER.warning(
                "开机服务 %s.%s 调用失败（%s），回落本机蓝牙广播",
                target[0],
                target[1],
                err,
            )
    elif (wake_service or "").strip():
        raise HomeAssistantError(
            f"开机服务名不合法：{wake_service}，应为 domain.service（如 esphome.esp32_c3_ble_zw_xgimi_wake）"
        )

    payload = build_wake_payload(address)
    ad_hex = (bytes([len(payload) + 1, 0xFF]) + payload).hex()
    _LOGGER.info("本机蓝牙开机广播包(%s): %s", address, payload.hex())
    try:
        await hass.async_add_executor_job(_run_btmgmt, ad_hex)
    except HomeAssistantError as err:
        if service_error is not None and target is not None:
            # 两条路都失败时把真正的第一现场说清楚，别只报“没有 btmgmt”
            raise HomeAssistantError(
                f"开机失败：ESP32 广播服务 {target[0]}.{target[1]} 调用失败（{service_error}），"
                f"本机蓝牙广播也不可用（{err}）"
            ) from err
        raise
    return "local"


@callback
def async_register_services(hass: HomeAssistant) -> None:
    if hass.data[DOMAIN].get("services_registered"):
        return
    hass.data[DOMAIN]["services_registered"] = True

    async def _send_key(call: ServiceCall) -> None:
        targets = _runtime_targets(hass, call)
        if not targets:
            raise HomeAssistantError("没有匹配的极米设备，请指定 entity_id 或 address")
        key = call.data[ATTR_KEY]
        for entry in targets:
            try:
                await entry.runtime_data.client.async_send_key_name(str(key))
            except XGimiBleError as err:
                raise HomeAssistantError(str(err)) from err

    async def _send_command(call: ServiceCall) -> None:
        targets = _runtime_targets(hass, call)
        if not targets:
            raise HomeAssistantError("没有匹配的极米设备，请指定 entity_id 或 address")
        name = str(call.data[ATTR_COMMAND])
        value = call.data.get(ATTR_VALUE)
        payload = call.data.get(ATTR_PAYLOAD)
        for entry in targets:
            try:
                if payload:
                    await entry.runtime_data.client.async_send_raw(payload)
                else:
                    await entry.runtime_data.client.async_send_command(name, value)
            except XGimiBleError as err:
                raise HomeAssistantError(str(err)) from err

    async def _get_state(call: ServiceCall) -> None:
        targets = _runtime_targets(hass, call)
        if not targets:
            raise HomeAssistantError("没有匹配的极米设备，请指定 entity_id 或 address")
        for entry in targets:
            state = await entry.runtime_data.client.async_get_state()
            _LOGGER.info("设备状态: %s", state)
            hass.states.async_set(
                f"sensor.{DOMAIN}_device_state", "ok", {"reply": state}
            )

    async def _wake(call: ServiceCall) -> None:
        targets = _runtime_targets(hass, call)
        if not targets:
            raise HomeAssistantError("没有匹配的极米设备，请指定 entity_id 或 address")
        for entry in targets:
            await async_broadcast_wake(
                hass,
                entry.data["address"],
                entry.data.get(CONF_WAKE_SERVICE),
                entry.data.get(CONF_WAKE_SERVICE_DATA),
            )

    async def _connect(call: ServiceCall) -> None:
        for entry in _runtime_targets(hass, call):
            try:
                await entry.runtime_data.client.async_connect()
            except XGimiBleError as err:
                raise HomeAssistantError(str(err)) from err

    async def _disconnect(call: ServiceCall) -> None:
        for entry in _runtime_targets(hass, call):
            await entry.runtime_data.client.async_disconnect()

    hass.services.async_register(DOMAIN, SERVICE_SEND_KEY, _send_key, SEND_KEY_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_COMMAND, _send_command, SEND_COMMAND_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_GET_STATE, _get_state, ADDRESS_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_WAKE, _wake, ADDRESS_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CONNECT, _connect, ADDRESS_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_DISCONNECT, _disconnect, ADDRESS_SCHEMA
    )
