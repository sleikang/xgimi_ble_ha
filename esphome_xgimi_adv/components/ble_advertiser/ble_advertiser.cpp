#include "ble_advertiser.h"

#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "esphome/components/esp32_ble/ble.h"

#ifndef USE_ESP32
#error "ble_advertiser 只能在 ESP32 上使用"
#endif

#ifndef USE_ESP32_BLE_ADVERTISING
#error "ble_advertiser 需要 esp32_ble_server（或 esp32_ble: advertising: true）提供广播层"
#endif

#include <cstdio>

namespace esphome {
namespace ble_advertiser {

static const char *const TAG = "ble_advertiser";
static constexpr uint16_t XGIMI_WAKE_SERVICE_UUID = 0x1812;  // HID，极米开机广播里附带的服务
static constexpr uint16_t XGIMI_CONN_SERVICE_UUID = 0xB003;  // App 的"连接唤醒"服务，开机时要摘掉

static int hex_val_(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

/// 宽松解析 hex：接受 "020106"、"02 01 06"、"0x02,0x01,0x06"、"02:01:06"
bool BLEAdvertiser::parse_hex_(const std::string &in, std::vector<uint8_t> &out) {
  out.clear();
  std::string digits;
  digits.reserve(in.size());
  for (char c : in) {
    if (hex_val_(c) >= 0) {
      digits.push_back(c);
    } else if (c == ' ' || c == ',' || c == ':' || c == '-' || c == '\n' || c == '\r' || c == '\t') {
      continue;
    } else if (c == 'x' || c == 'X') {
      continue;  // 0x 前缀
    }
  }
  if (digits.size() % 2 != 0) {
    ESP_LOGE(TAG, "hex 长度必须是偶数: %s", in.c_str());
    return false;
  }
  out.reserve(digits.size() / 2);
  for (size_t i = 0; i < digits.size(); i += 2) {
    out.push_back(static_cast<uint8_t>((hex_val_(digits[i]) << 4) | hex_val_(digits[i + 1])));
  }
  return !out.empty();
}

bool BLEAdvertiser::parse_mac_(const std::string &mac, uint8_t out[6]) {
  std::string digits;
  for (char c : mac) {
    if (hex_val_(c) >= 0) digits.push_back(c);
  }
  if (digits.size() != 12) {
    ESP_LOGE(TAG, "MAC 格式不对: %s", mac.c_str());
    return false;
  }
  for (int i = 0; i < 6; i++) {
    out[i] = static_cast<uint8_t>((hex_val_(digits[i * 2]) << 4) | hex_val_(digits[i * 2 + 1]));
  }
  return true;
}

void BLEAdvertiser::setup() {
  if (esp32_ble::global_ble == nullptr) {
    ESP_LOGE(TAG, "esp32_ble 未就绪，广播组件不可用");
    return;
  }
  ESP_LOGI(TAG, "广播器就绪：走 ESPHome BLEAdvertising 单通道，不再抢 Bluedroid 广播实例");
}

esp32_ble::ESPBTUUID BLEAdvertiser::b005_uuid_() const {
  if (this->phone_id_.size() != 12) return {};
  return esp32_ble::ESPBTUUID::from_raw("0000B005-0000-1000-8000-" + this->phone_id_);
}

void BLEAdvertiser::set_gateway_manufacturer(const std::vector<uint8_t> &data) {
  this->gateway_manufacturer_ = data;
  if (this->active_) {
    // 开机广播正在进行，等它结束再还原，避免把开机数据提前覆盖掉
    return;
  }
  if (esp32_ble::global_ble == nullptr) return;
  esp32_ble::global_ble->advertising_set_manufacturer_data(this->gateway_manufacturer_);
  esp32_ble::global_ble->advertising_refresh();
}

void BLEAdvertiser::apply_() {
  auto *ble = esp32_ble::global_ble;
  if (ble == nullptr) return;

  if (this->xgimi_mode_) {
    // 开机广播只留 flags + 0x1812 + manufacturer，和 App 的 buildOpenData 一致；
    // B003 / B005 是"手机要连你"的信号，带着会让投影仪转去等连接。
    ble->advertising_remove_service_uuid(esp32_ble::ESPBTUUID::from_uint16(XGIMI_CONN_SERVICE_UUID));
    auto b005 = this->b005_uuid_();
    if (b005.is_set()) ble->advertising_remove_service_uuid(b005);
  }
  for (uint16_t uuid : this->extra_uuids_) {
    ble->advertising_add_service_uuid(esp32_ble::ESPBTUUID::from_uint16(uuid));
  }
  ble->advertising_set_manufacturer_data(this->manuf_);
  ble->advertising_refresh();
}

void BLEAdvertiser::restore_() {
  auto *ble = esp32_ble::global_ble;
  this->active_ = false;
  if (ble == nullptr) return;

  if (this->xgimi_mode_) {
    ble->advertising_remove_service_uuid(esp32_ble::ESPBTUUID::from_uint16(XGIMI_WAKE_SERVICE_UUID));
    // 网关的两个服务挂回去（先删再加，避免重复堆积）
    ble->advertising_remove_service_uuid(esp32_ble::ESPBTUUID::from_uint16(XGIMI_CONN_SERVICE_UUID));
    ble->advertising_add_service_uuid(esp32_ble::ESPBTUUID::from_uint16(XGIMI_CONN_SERVICE_UUID));
    auto b005 = this->b005_uuid_();
    if (b005.is_set()) {
      ble->advertising_remove_service_uuid(b005);
      ble->advertising_add_service_uuid(b005);
    }
  }
  for (uint16_t uuid : this->extra_uuids_) {
    ble->advertising_remove_service_uuid(esp32_ble::ESPBTUUID::from_uint16(uuid));
  }
  this->extra_uuids_.clear();
  this->xgimi_mode_ = false;

  ble->advertising_set_manufacturer_data(this->gateway_manufacturer_);
  ble->advertising_refresh();
  ESP_LOGI(TAG, "广播已还原为 GATT 网关（厂商数据 %u 字节）",
           static_cast<unsigned>(this->gateway_manufacturer_.size()));
}

void BLEAdvertiser::begin_(std::vector<uint8_t> manuf, bool xgimi_mode, const std::vector<uint16_t> &extra_uuids,
                           uint32_t duration_ms, const char *what) {
  if (manuf.empty()) {
    ESP_LOGE(TAG, "%s: 广播数据为空，忽略", what);
    return;
  }
  if (this->active_) this->restore_();  // 上一次还没播完，先还原再重新开始

  this->manuf_ = std::move(manuf);
  this->xgimi_mode_ = xgimi_mode;
  this->extra_uuids_ = extra_uuids;
  this->duration_ms_ = duration_ms;
  this->forever_ = duration_ms == 0;
  this->stop_at_ = this->forever_ ? 0 : millis() + duration_ms;
  this->active_ = true;

  this->apply_();

  char dur_str[16];
  if (this->forever_) {
    snprintf(dur_str, sizeof(dur_str), "until stop");
  } else {
    snprintf(dur_str, sizeof(dur_str), "%ums", static_cast<unsigned>(duration_ms));
  }
  ESP_LOGI(TAG, "%s: 厂商数据 %u 字节 时长=%s 额外UUID=%u", what,
           static_cast<unsigned>(this->manuf_.size()), dur_str,
           static_cast<unsigned>(this->extra_uuids_.size()));
}

void BLEAdvertiser::advertise_raw(const std::string &adv_hex, const std::string &rsp_hex, uint32_t duration_ms,
                                  bool connectable, uint32_t interval_ms) {
  std::vector<uint8_t> adv;
  if (!parse_hex_(adv_hex, adv)) {
    ESP_LOGE(TAG, "adv payload 解析失败，应为 hex 字符串");
    return;
  }

  // 按 AD 结构挑出能用的部分：Manufacturer Data(0xFF) / 16 位服务 UUID(0x02,0x03)
  std::vector<uint8_t> manuf;
  std::vector<uint16_t> uuids;
  size_t i = 0;
  while (i + 1 < adv.size()) {
    const size_t len = adv[i];
    if (len == 0 || i + 1 + len > adv.size()) break;
    const uint8_t type = adv[i + 1];
    const uint8_t *value = adv.data() + i + 2;
    const size_t vlen = len - 1;
    if (type == 0xFF && vlen >= 2) {
      manuf.assign(value, value + vlen);
    } else if ((type == 0x02 || type == 0x03) && vlen >= 2) {
      for (size_t j = 0; j + 1 < vlen; j += 2) {
        uuids.push_back(static_cast<uint16_t>(value[j] | (value[j + 1] << 8)));
      }
    }
    i += 1 + len;
  }
  if (!rsp_hex.empty()) {
    ESP_LOGW(TAG, "scan response 已交给 ESPHome 统一生成（设备名 + TX power），忽略传入的 scan_response");
  }
  if (manuf.empty() && uuids.empty()) {
    ESP_LOGE(TAG, "payload 里没有 Manufacturer Data，也没有 16 位服务 UUID，无法经 BLEAdvertising 广播");
    return;
  }
  this->begin_(std::move(manuf), false, uuids, duration_ms, "原始广播");
}

void BLEAdvertiser::advertise_manufacturer(uint32_t company_id, const std::string &data_hex, uint32_t service_uuid,
                                           uint32_t duration_ms, bool connectable, uint32_t interval_ms) {
  std::vector<uint8_t> data;
  if (!parse_hex_(data_hex, data)) {
    ESP_LOGE(TAG, "厂商数据解析失败，应为 hex 字符串");
    return;
  }
  std::vector<uint8_t> manuf;
  manuf.push_back(static_cast<uint8_t>(company_id & 0xFF));
  manuf.push_back(static_cast<uint8_t>((company_id >> 8) & 0xFF));
  manuf.insert(manuf.end(), data.begin(), data.end());

  std::vector<uint16_t> uuids;
  if (service_uuid != 0 && service_uuid <= 0xFFFF) uuids.push_back(static_cast<uint16_t>(service_uuid));

  this->begin_(std::move(manuf), false, uuids, duration_ms, "厂商数据广播");
}

void BLEAdvertiser::advertise_xgimi(const std::string &mac, uint32_t duration_ms, bool connectable,
                                    uint32_t interval_ms) {
  uint8_t m[6];
  if (!parse_mac_(mac, m)) return;

  // 与 APK BleConfig.buildOpenData 一致：company 70 + 00 | MAC 倒序 6 字节 | FF FF FF | "2CRKTM"
  std::vector<uint8_t> manuf;
  manuf.reserve(18);
  manuf.push_back(70);  // 0x0046 小端
  manuf.push_back(0);
  manuf.push_back(0x00);
  for (int i = 5; i >= 0; i--) manuf.push_back(m[i]);
  manuf.push_back(0xFF);
  manuf.push_back(0xFF);
  manuf.push_back(0xFF);
  for (const char *c = "2CRKTM"; *c; c++) manuf.push_back(static_cast<uint8_t>(*c));

  this->begin_(std::move(manuf), true, {XGIMI_WAKE_SERVICE_UUID}, duration_ms, "极米开机广播");
}

void BLEAdvertiser::stop_adv() {
  if (!this->active_) return;
  this->restore_();
}

void BLEAdvertiser::loop() {
  if (!this->active_ || this->forever_) return;
  if (millis() >= this->stop_at_) this->restore_();
}

void BLEAdvertiser::dump_config() {
  ESP_LOGCONFIG(TAG, "通用 BLE 广播器:");
  ESP_LOGCONFIG(TAG, "  广播层：ESPHome BLEAdvertising（与 esp32_ble_server 共用同一个实例）");
  ESP_LOGCONFIG(TAG, "  网关厂商数据：%u 字节", static_cast<unsigned>(this->gateway_manufacturer_.size()));
  ESP_LOGCONFIG(TAG, "  phone_id：%s", this->phone_id_.empty() ? "(未配置，B005 无法临时摘除)" : this->phone_id_.c_str());
}

}  // namespace ble_advertiser
}  // namespace esphome
