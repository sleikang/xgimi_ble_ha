"""配置流程：极米账号登录 / 广播发现 / 手动 MAC。"""

from __future__ import annotations

import json
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .cloud import (
    XGimiCloudError,
    async_device_extra_info,
    async_device_list,
    async_login_sms,
    async_shared_device_list,
    async_send_sms,
    device_label,
    format_mac,
    merged_devices,
    normalize_mac,
)
from .const import (
    ADV_SERVICE_UUID,
    CONF_ACCESS_TOKEN,
    CONF_LAN_AUTH,
    CONF_LAN_IP,
    CONF_LAN_PORT,
    CONF_MODEL,
    CONF_OPEN_ID,
    CONF_PHONE,
    CONF_SN,
    CONF_TOKEN,
    CONF_BLE_GATEWAY_SN,
    CONF_BLE_KEY_SERVICE,
    CONF_WAKE_SERVICE,
    CONF_WAKE_SERVICE_DATA,
    DOMAIN,
    LAN_DEFAULT_PORT,
    MANUFACTURER_ID,
)

_LOGGER = logging.getLogger(__name__)


def _parse_lan_port(info: dict[str, Any]) -> int | None:
    """从 features 里取 TCP 端口（形如 {"isTcp":true,"port":13145}）。"""
    raw = info.get("features")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if isinstance(raw, dict) and raw.get("isTcp") and raw.get("port"):
        try:
            return int(raw["port"])
        except (TypeError, ValueError):
            return None
    return None


class XGimiBleConfigFlow(ConfigFlow, domain=DOMAIN):
    """广播自动发现 + 账号登录 + 手动输入。"""

    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._name: str | None = None
        self._phone: str | None = None
        self._extra: dict[str, Any] = {}
        self._devices: list[dict[str, Any]] = []
        self._extra_info: dict[str, Any] = {}
        self._suggested_address: str | None = None
        self._suggested_lan_ip: str = ""
        self._suggested_lan_port: int = LAN_DEFAULT_PORT
        self._detail: str = ""

    # ------------------------------------------------------ 广播自动发现
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        address = format_mac(discovery_info.address)
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        self._address = address
        self._name = discovery_info.name or "极米投影仪"
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=self._name or "极米投影仪",
                data={
                    CONF_ADDRESS: self._address,
                    CONF_NAME: self._name or "极米投影仪",
                    **self._extra,
                },
            )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": self._name or "",
                "address": self._address or "",
            },
        )

    # ------------------------------------------------------ 入口菜单
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="user", menu_options=["account", "scan", "manual"]
        )

    # ------------------------------------------------------ 扫描列表
    async def async_step_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            address = format_mac(user_input[CONF_ADDRESS])
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            info = {
                format_mac(i.address): i
                for i in async_discovered_service_info(self.hass, connectable=True)
            }.get(address)
            name = (info.name if info else None) or "极米投影仪"
            return self.async_create_entry(
                title=name,
                data={CONF_ADDRESS: address, CONF_NAME: name, **self._extra},
            )

        candidates = {
            format_mac(i.address): f"{i.name or '未知设备'} ({i.address}) RSSI {i.rssi}"
            for i in self._xgimi_devices()
        }
        if not candidates:
            return self.async_abort(reason="no_devices")
        return self.async_show_form(
            step_id="scan",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(candidates)}),
        )

    def _xgimi_devices(self) -> list[BluetoothServiceInfoBleak]:
        """扫广播里的极米设备；蓝牙集成没起来时不能崩流程。"""
        result = []
        try:
            infos = async_discovered_service_info(self.hass, connectable=True)
        except Exception as err:  # noqa: BLE001 - 蓝牙未加载时会抛 RuntimeError
            _LOGGER.debug("读取蓝牙广播失败: %s", err)
            return result
        for info in infos:
            if (
                MANUFACTURER_ID in (info.manufacturer_data or {})
                or "XGIMI" in (info.name or "").upper()
                or ADV_SERVICE_UUID in (info.service_uuids or [])
            ):
                result.append(info)
        return result

    # ------------------------------------------------------ 账号登录
    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            phone = str(user_input[CONF_PHONE]).strip()
            try:
                await async_send_sms(self.hass, phone)
            except (XGimiCloudError, OSError, TimeoutError) as err:
                _LOGGER.warning("发送验证码失败: %s", err)
                self._detail = str(err)
                errors["base"] = "sms_failed"
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("发送验证码出现未预期异常")
                self._detail = f"{type(err).__name__}: {err}"
                errors["base"] = "unknown_error"
            else:
                self._phone = phone
                self._detail = ""
                return await self.async_step_account_code()

        return self.async_show_form(
            step_id="account",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PHONE): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.TEL)
                    )
                }
            ),
            description_placeholders={"detail": self._detail or "—"},
            errors=errors,
        )

    async def async_step_account_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                result = await async_login_sms(
                    self.hass, self._phone or "", str(user_input["code"]).strip()
                )
            except (XGimiCloudError, OSError, TimeoutError) as err:
                _LOGGER.warning("登录失败: %s", err)
                self._detail = str(err)
                errors["base"] = "auth_failed"
            except Exception as err:  # noqa: BLE001 - 兜底，避免 HA 显示 Unknown error
                _LOGGER.exception("登录时出现未预期异常")
                self._detail = f"{type(err).__name__}: {err}"
                errors["base"] = "unknown_error"
            else:
                self._extra = {
                    CONF_PHONE: self._phone,
                    CONF_OPEN_ID: result.get("open_id"),
                    CONF_TOKEN: result.get("token"),
                    CONF_ACCESS_TOKEN: result.get("access_token"),
                }
                if result.get("nickname"):
                    self._name = str(result["nickname"])
                try:
                    # 设备列表要的是 user.access.accessToken，不是登录返回的 JWT token
                    access_token = result.get("access_token") or result.get("token") or ""
                    owned = await async_device_list(
                        self.hass, result.get("open_id"), access_token
                    )
                    shared = await async_shared_device_list(
                        self.hass, result.get("open_id"), access_token
                    )
                    self._devices = merged_devices(owned, shared)
                    # 只有 listDeviceExtraInfo 会给蓝牙 MAC / IP / 在线状态
                    self._extra_info = await async_device_extra_info(
                        self.hass,
                        result.get("open_id"),
                        access_token,
                        [str(d.get("sn")) for d in self._devices if d.get("sn")],
                    )
                except (XGimiCloudError, OSError, TimeoutError) as err:
                    _LOGGER.debug("拉取设备列表失败: %s", err)
                    self._devices = []
                except Exception as err:  # noqa: BLE001 - 结构变化时也不要把流程打崩
                    _LOGGER.exception("拉取设备列表出现未预期异常")
                    self._detail = f"{type(err).__name__}: {err}"
                    self._devices = []
                try:
                    if self._devices:
                        return await self.async_step_account_pick()
                    return await self.async_step_manual()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("进入下一步失败")
                    self._detail = f"{type(err).__name__}: {err}"
                    errors["base"] = "unknown_error"

        return self.async_show_form(
            step_id="account_code",
            data_schema=vol.Schema({vol.Required("code"): str}),
            description_placeholders={
                "phone": self._phone or "",
                "detail": self._detail or "—",
            },
            errors=errors,
        )

    async def async_step_account_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """从账号设备里挑一台，预填名称 / SN / 型号 / 蓝牙 MAC。"""
        if user_input is not None:
            try:
                index = int(user_input["device"])
                item = self._devices[index]
            except (KeyError, ValueError, IndexError, TypeError):
                _LOGGER.warning("设备选择无效: %s", user_input)
                return self.async_show_form(
                    step_id="account_pick",
                    data_schema=vol.Schema(
                        {
                            vol.Required("device"): vol.In(
                                {
                                    str(i): self._label_with_state(d)
                                    for i, d in enumerate(self._devices)
                                }
                            )
                        }
                    ),
                    errors={"base": "invalid_device"},
                )
            sn = str(item.get("sn") or item.get("productSn") or "")
            info = self._extra_info.get(sn) or {}
            mac = normalize_mac(info) or normalize_mac(item)
            # 局域网通道：listDeviceExtraInfo 直接给了 intranetIp 与 TCP 端口
            if info.get("intranetIp"):
                self._suggested_lan_ip = str(info["intranetIp"])
            port = _parse_lan_port(info)
            if port:
                self._suggested_lan_port = port
            self._extra.update(
                {
                    CONF_SN: sn or None,
                    CONF_MODEL: info.get("deviceMode")
                    or item.get("xgimiProductName")
                    or item.get("productName"),
                }
            )
            name = info.get("name") or item.get("productName")
            if name:
                self._name = str(name)
            if mac:
                self._suggested_address = mac
            return await self.async_step_manual()

        options = {str(i): self._label_with_state(d) for i, d in enumerate(self._devices)}
        return self.async_show_form(
            step_id="account_pick",
            data_schema=vol.Schema({vol.Required("device"): vol.In(options)}),
        )

    def _label_with_state(self, item: dict[str, Any]) -> str:
        """下拉项里带上 SN、蓝牙 MAC、在线状态，方便辨认。"""
        sn = str(item.get("sn") or item.get("productSn") or "")
        info = self._extra_info.get(sn) or {}
        label = device_label(item)
        extras = []
        mac = normalize_mac(info) or normalize_mac(item)
        if mac:
            extras.append(f"BLE {mac}")
        if info.get("isOnline") is True:
            extras.append("已联网")
        elif info:
            extras.append("离线")
        return f"{label} · {' / '.join(extras)}" if extras else label

    # ------------------------------------------------------ 手动 MAC
    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                address = format_mac(user_input[CONF_ADDRESS])
            except (ValueError, IndexError):
                errors["base"] = "invalid_mac"
            else:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                name = (
                    user_input.get(CONF_NAME)
                    or self._name
                    or "极米投影仪"
                )
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_ADDRESS: address,
                        CONF_NAME: name,
                        CONF_MODEL: user_input.get(CONF_MODEL),
                        CONF_LAN_IP: (user_input.get(CONF_LAN_IP) or "").strip()
                        or None,
                        CONF_LAN_PORT: int(
                            user_input.get(CONF_LAN_PORT) or LAN_DEFAULT_PORT
                        ),
                        CONF_LAN_AUTH: (user_input.get(CONF_LAN_AUTH) or "").strip()
                        or None,
                        **self._extra,
                    },
                )

        discovered = self._xgimi_devices()
        suggested = (
            self._address
            or self._suggested_address
            or (format_mac(discovered[0].address) if discovered else "")
        )
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=suggested): str,
                    vol.Optional(CONF_NAME, default=self._name or "极米投影仪"): str,
                    vol.Optional(
                        CONF_MODEL, default=str(self._extra.get(CONF_MODEL) or "")
                    ): str,
                    vol.Optional(
                        CONF_LAN_IP, default=self._suggested_lan_ip
                    ): str,
                    vol.Optional(
                        CONF_LAN_PORT, default=self._suggested_lan_port
                    ): vol.Coerce(int),
                    vol.Optional(CONF_LAN_AUTH, default=""): str,
                }
            ),
            description_placeholders={
                "found": "\n".join(f"{i.name} ({i.address})" for i in discovered)
                or "未扫描到广播中的极米设备",
                "detail": self._detail or "—",
            },
            errors=errors,
        )

    # ------------------------------------------------------ 选项
    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return XGimiOptionsFlow()


class XGimiOptionsFlow(OptionsFlow):
    """改名称 / 型号。"""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                title=user_input.get(CONF_NAME) or self.config_entry.title,
                data={**self.config_entry.data, **user_input},
            )
            return self.async_create_entry(title="", data={})

        data = self.config_entry.data
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_NAME, default=data.get(CONF_NAME, "极米投影仪")
                    ): str,
                    vol.Optional(CONF_MODEL, default=data.get(CONF_MODEL) or ""): str,
                    vol.Optional(
                        CONF_LAN_IP, default=data.get(CONF_LAN_IP) or ""
                    ): str,
                    vol.Optional(
                        CONF_LAN_PORT,
                        default=int(data.get(CONF_LAN_PORT) or LAN_DEFAULT_PORT),
                    ): vol.Coerce(int),
                    vol.Optional(
                        CONF_LAN_AUTH, default=data.get(CONF_LAN_AUTH) or ""
                    ): str,
                    vol.Optional(
                        CONF_WAKE_SERVICE, default=data.get(CONF_WAKE_SERVICE) or ""
                    ): str,
                    vol.Optional(
                        CONF_WAKE_SERVICE_DATA,
                        default=data.get(CONF_WAKE_SERVICE_DATA) or "",
                    ): str,
                    vol.Optional(
                        CONF_BLE_KEY_SERVICE, default=data.get(CONF_BLE_KEY_SERVICE) or ""
                    ): str,
                    vol.Optional(
                        CONF_BLE_GATEWAY_SN,
                        default=data.get(CONF_BLE_GATEWAY_SN)
                        or data.get(CONF_SN)
                        or "",
                    ): str,
                }
            ),
        )
