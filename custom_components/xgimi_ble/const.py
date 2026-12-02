"""常量与逆向得到的协议参数（来自 com.xgimi.zhushou 反编译结果）。"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "xgimi_ble"
NAME: Final = "XGIMI BLE"
MANUFACTURER: Final = "XGIMI"

# ---------------------------------------------------------------- BLE GATT
# com/xgimi/control/bluetooth/BleConfig.java
# SERVICE_UUID = UUID.fromString("0000a000-0000-1000-8000-00805f9b34fb")
SERVICE_UUID: Final = "0000a000-0000-1000-8000-00805f9b34fb"
# mCharacteristicRead：投影仪读 / 手机 notify
CHAR_NOTIFY_UUID: Final = "0000a010-0000-1000-8000-00805f9b34fb"
# mCharacteristicWrite：投影仪写入（遥控按键、请求）
CHAR_WRITE_UUID: Final = "0000a020-0000-1000-8000-00805f9b34fb"

# 广播应答服务的 UUID，用于扫描发现投影仪
# UUID_ADV_RESPOND = UUID.fromString("0000b002-0000-1000-8000-00805f9b34fb")
ADV_SERVICE_UUID: Final = "0000b002-0000-1000-8000-00805f9b34fb"
# 厂商 ID：316 = 0x013C，厂商数据以 "XGIMI" 开头
MANUFACTURER_ID: Final = 316
# 开机广播使用的厂商 ID：70 = 0x0046
WAKE_MANUFACTURER_ID: Final = 70
XGIMI_MFR_PREFIX: Final = b"XGIMI"

# ------------------------------------------------------------ 遥控键值
# com/xgimi/zhushou/devices/remote/bluetooth/BluetoothRemoteDialog.java
KEY_CODES: Final = {
    "left": 0,
    "right": 1,
    "up": 2,
    "down": 3,
    "ok": 4,
    "home": 5,
    "back": 6,
    "volume_up": 7,
    "volume_down": 8,
    "menu": 9,
    "menu_long": 14,
    "power": 116,
}

# ------------------------------------------------------------ 局域网
# com/xgimi/control/manager/ConnectManagerV2.java
#   REMOTE_TCP_PORT = 13145（与 listDeviceExtraInfo 的 features.port 一致）
#   REMOTE_KEY_PORT = 16735（老设备 UDP 明文按键）
LAN_DEFAULT_PORT: Final = 13145
LAN_UDP_KEY_PORT: Final = 16735
LAN_HEARTBEAT_SECONDS: Final = 30

# com/xgimi/control/bean/key/GMKeyTcpCommandFactory.java
# 键值 → TCP 报文 code（action 固定 "3" = 按下并抬起）
KEY_TCP_CODES: Final = {
    "left": "1",
    "right": "2",
    "up": "3",
    "down": "4",
    "ok": "5",
    "back": "6",
    "menu": "7",
    "home": "8",
    "volume_up": "9",
    "volume_down": "10",
    "menu_long": "12",
    "power": "13",  # 13 = 直接关机
}

# com/xgimi/control/bean/key/Consants.java（UDP 老协议明文）
KEY_UDP_CODES: Final = {
    "left": "KEYPRESSES:50",
    "right": "KEYPRESSES:37",
    "up": "KEYPRESSES:36",
    "down": "KEYPRESSES:38",
    "ok": "KEYPRESSES:49",
    "back": "KEYPRESSES:48",
    "home": "KEYPRESSES:35",
    "menu": "KEYPRESSES:139",
    "volume_up": "KEYPRESSES:115",
    "volume_down": "KEYPRESSES:114",
    "menu_long": "KEYPRESSES:251",
    "power": "KEYPRESSES:116",
}

# 握手 / 断开
CMD_CONNECT: Final = 200
CMD_DISCONNECT: Final = 400

# 通知回来的状态值（与指令同值域）
STATE_CONNECTED: Final = 200
STATE_DISCONNECTED: Final = 400

# BLE 特征值写入格式：Android setValue(int, 20, 0) → 4 字节整数
PAYLOAD_LENGTH: Final = 4

# ---------------------------------------------------------------- 配置项
CONF_ADDRESS: Final = "address"
CONF_NAME: Final = "name"
CONF_MODEL: Final = "model"
CONF_SN: Final = "sn"
CONF_PHONE: Final = "phone"
CONF_OPEN_ID: Final = "open_id"
CONF_TOKEN: Final = "token"
CONF_ACCESS_TOKEN: Final = "access_token"
CONF_DEVICE_ID: Final = "device_id"
CONF_LAN_IP: Final = "lan_ip"
CONF_LAN_PORT: Final = "lan_port"
CONF_LAN_AUTH: Final = "lan_auth"
CONF_PREFER_LAN: Final = "prefer_lan"
CONF_ENABLE_CLOUD: Final = "enable_cloud"
# 开机服务：填 HA 服务名（如 esphome.esp32_c3_ble_zw_xgimi_wake），电源开关开机时优先调用它
CONF_WAKE_SERVICE: Final = "wake_service"
CONF_WAKE_SERVICE_DATA: Final = "wake_service_data"
# 蓝牙网关按键服务：填 ESP32 GATT 网关的按键服务名（如 esphome.esp32_c3_ble_zw_xgimi_gatt_key），
# 蓝牙模式下按键/关机都改走它
CONF_BLE_KEY_SERVICE: Final = "ble_key_service"
CONF_BLE_GATEWAY_SN: Final = "ble_gateway_sn"

# ---------------------------------------------------------------- 云端
# com/xgimi/api/ApiConfig.java → production
HOST_SUPER_APP: Final = "https://superapp.xgimi.com"
HOST_MOBILE: Final = "https://mobile-api.xgimi.com"
HOST_SCREEN_API: Final = "https://screenapi.xgimi.com"

# com/xgimi/api/ApiService.java
API_SEND_SMS: Final = "/app/v4/account/sendSmsCode"
API_LOGIN_SMS: Final = "/api/v1/user/access"
API_DEVICE_LIST: Final = "/app/v4/device/new/list"
API_SHARED_DEVICE_LIST: Final = "/app/v4/device/pageQuerySharedDevice"
API_DEVICE_EXTRA: Final = "/app/v4/device/listDeviceExtraInfo"

# 与 APK 中一致的默认请求头（ApiConfig.getHeaderMap）
CLOUD_HEADERS: Final = {
    "model": "XGIMI",
    "brand": "XGIMI",
    "language": "zh",
    "system": "Android 12",
    "version": "31",
    "SDKVersion": "31",
    "pixelRatio": "1.0",
}

# 广播存在判定窗口：超过该时间没有收到广播视为不在线
ADV_PRESENCE_TIMEOUT: Final = timedelta(seconds=90)
SCAN_INTERVAL: Final = timedelta(seconds=30)
