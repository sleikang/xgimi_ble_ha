CODEOWNERS = ["@sleikang"]
DEPENDENCIES = ["esp32", "esp32_ble"]

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

ble_advertiser_ns = cg.esphome_ns.namespace("ble_advertiser")
BLEAdvertiser = ble_advertiser_ns.class_("BLEAdvertiser", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(BLEAdvertiser),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
