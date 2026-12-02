CODEOWNERS = ["@sleikang"]
DEPENDENCIES = ["esp32", "esp32_ble"]

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

CONF_PHONE_ID = "phone_id"
CONF_TV_SN = "tv_sn"

ble_advertiser_ns = cg.esphome_ns.namespace("ble_advertiser")
BLEAdvertiser = ble_advertiser_ns.class_("BLEAdvertiser", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(BLEAdvertiser),
        # 12 位十六进制；和 tv_sn 一起拼成 24 位 BLE 设备名
        cv.Optional(CONF_PHONE_ID, default=""): cv.string,
        # 12 位投影仪 SN；留空则等 HA 下发
        cv.Optional(CONF_TV_SN, default=""): cv.string,
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    # 广播内容全部改走 ESPHome 的 BLEAdvertising（和 esp32_ble_server 同一个实例），
    # 需要这两个宏才能拿到 BLEAdvertising / ESPBTUUID
    cg.add_define("USE_ESP32_BLE_ADVERTISING")
    cg.add_define("USE_ESP32_BLE_UUID")

    var = cg.new_Pvariable(config[CONF_ID])
    if config[CONF_PHONE_ID]:
        cg.add(var.set_phone_id(config[CONF_PHONE_ID]))
    if config[CONF_TV_SN]:
        cg.add(var.set_tv_sn(config[CONF_TV_SN]))
    await cg.register_component(var, config)
