#include "ble_advertiser.h"

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

#ifndef USE_ESP32
#error "ble_advertiser 只能在 ESP32 上使用"
#endif

#include <esp_gap_ble_api.h>

#include <cstdio>

namespace esphome {
namespace ble_advertiser {

static const char *const TAG = "ble_advertiser";
static constexpr size_t MAX_ADV_LEN = 31;

static int hex_val_(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

/// 宽松解析 hex：接受 "020106"、"02 01 06"、"0x02,0x01,0x06"、"02:01:06"
static bool parse_hex_(const std::string &in, std::vector<uint8_t> &out) {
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

static bool parse_mac_(const std::string &mac, uint8_t out[6]) {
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

void BLEAdvertiser::setup() { ESP_LOGI(TAG, "通用 BLE 广播器就绪，等待服务调用"); }

void BLEAdvertiser::reset_state_() {
  this->running_ = false;
  this->advertising_ = false;
  this->adv_data_set_ = false;
  this->rsp_data_set_ = false;
  this->tries_ = 0;
  this->last_try_ = 0;
}

bool BLEAdvertiser::start_(const std::vector<uint8_t> &adv, const std::vector<uint8_t> &rsp,
                           uint32_t duration_ms, bool connectable, uint32_t interval_ms) {
  if (adv.empty()) {
    ESP_LOGE(TAG, "广播数据为空，忽略");
    return false;
  }
  if (adv.size() > MAX_ADV_LEN) {
    ESP_LOGW(TAG, "adv 数据 %u 字节超过 31，已截断", static_cast<unsigned>(adv.size()));
  }
  if (rsp.size() > MAX_ADV_LEN) {
    ESP_LOGW(TAG, "scan response %u 字节超过 31，已截断", static_cast<unsigned>(rsp.size()));
  }

  if (this->advertising_) {
    esp_ble_gap_stop_advertising();
  }
  this->reset_state_();

  this->adv_.assign(adv.begin(), adv.begin() + std::min(adv.size(), MAX_ADV_LEN));
  this->rsp_.assign(rsp.begin(), rsp.begin() + std::min(rsp.size(), MAX_ADV_LEN));
  this->duration_ms_ = duration_ms;
  this->interval_ms_ = interval_ms == 0 ? 100 : interval_ms;
  this->connectable_ = connectable;
  this->forever_ = duration_ms == 0;
  this->stop_at_ = this->forever_ ? 0 : millis() + duration_ms;
  this->running_ = true;

  char dur_str[16];
  if (this->forever_) {
    snprintf(dur_str, sizeof(dur_str), "until stop");
  } else {
    snprintf(dur_str, sizeof(dur_str), "%ums", static_cast<unsigned>(duration_ms));
  }
  ESP_LOGI(TAG, "广播请求: adv=%u 字节 rsp=%u 字节 时长=%s 可连接=%s 间隔=%ums",
           static_cast<unsigned>(this->adv_.size()), static_cast<unsigned>(this->rsp_.size()), dur_str,
           connectable ? "是" : "否", static_cast<unsigned>(this->interval_ms_));
  return true;
}

void BLEAdvertiser::advertise_raw(const std::string &adv_hex, const std::string &rsp_hex, uint32_t duration_ms,
                                  bool connectable, uint32_t interval_ms) {
  std::vector<uint8_t> adv, rsp;
  if (!parse_hex_(adv_hex, adv)) {
    ESP_LOGE(TAG, "adv payload 解析失败，应为 hex 字符串");
    return;
  }
  if (!rsp_hex.empty() && !parse_hex_(rsp_hex, rsp)) {
    ESP_LOGE(TAG, "scan response 解析失败，忽略该字段");
    rsp.clear();
  }
  this->start_(adv, rsp, duration_ms, connectable, interval_ms);
}

void BLEAdvertiser::advertise_manufacturer(uint32_t company_id, const std::string &data_hex, uint32_t service_uuid,
                                           uint32_t duration_ms, bool connectable, uint32_t interval_ms) {
  std::vector<uint8_t> data;
  if (!parse_hex_(data_hex, data)) {
    ESP_LOGE(TAG, "厂商数据解析失败，应为 hex 字符串");
    return;
  }

  std::vector<uint8_t> adv;
  std::vector<uint8_t> rsp;

  // Flags: LE General Discoverable + BR/EDR Not Supported
  adv.push_back(0x02);
  adv.push_back(0x01);
  adv.push_back(0x06);

  if (service_uuid != 0 && service_uuid <= 0xFFFF) {
    adv.push_back(0x03);
    adv.push_back(0x03);
    adv.push_back(static_cast<uint8_t>(service_uuid & 0xFF));
    adv.push_back(static_cast<uint8_t>((service_uuid >> 8) & 0xFF));
  }

  // Manufacturer Data: len = 1(type) + 2(company) + N
  if (data.size() + 3 > 255) {
    ESP_LOGE(TAG, "厂商数据过长");
    return;
  }
  const size_t manuf_len = data.size() + 3;
  const std::vector<uint8_t> manuf = [&]() {
    std::vector<uint8_t> m;
    m.push_back(static_cast<uint8_t>(manuf_len));
    m.push_back(0xFF);
    m.push_back(static_cast<uint8_t>(company_id & 0xFF));
    m.push_back(static_cast<uint8_t>((company_id >> 8) & 0xFF));
    m.insert(m.end(), data.begin(), data.end());
    return m;
  }();

  // 放不下就整段挪到 scan response，保证厂商数据不被截断
  if (adv.size() + manuf.size() <= MAX_ADV_LEN) {
    adv.insert(adv.end(), manuf.begin(), manuf.end());
  } else {
    rsp.insert(rsp.end(), manuf.begin(), manuf.end());
  }

  this->start_(adv, rsp, duration_ms, connectable, interval_ms);
}

void BLEAdvertiser::advertise_xgimi(const std::string &mac, uint32_t duration_ms, bool connectable,
                                    uint32_t interval_ms) {
  uint8_t m[6];
  if (!parse_mac_(mac, m)) {
    return;
  }
  // 与 APK BleConfig.buildOpenData 一致：00 | MAC 倒序 6 字节 | FF FF FF | "2CRKTM"
  std::vector<uint8_t> data;
  data.reserve(16);
  data.push_back(0x00);
  for (int i = 5; i >= 0; i--) data.push_back(m[i]);
  data.push_back(0xFF);
  data.push_back(0xFF);
  data.push_back(0xFF);
  for (const char *c = "2CRKTM"; *c; c++) data.push_back(static_cast<uint8_t>(*c));

  this->advertise_manufacturer(70, [&]() {
    std::string hex;
    hex.reserve(data.size() * 2);
    char buf[3];
    for (auto b : data) {
      snprintf(buf, sizeof(buf), "%02X", b);
      hex += buf;
    }
    return hex;
  }(), 0x1812, duration_ms, connectable, interval_ms);
}

void BLEAdvertiser::stop_adv() {
  if (this->advertising_) {
    esp_err_t err = esp_ble_gap_stop_advertising();
    if (err != ESP_OK) ESP_LOGW(TAG, "停止广播失败: 0x%X", err);
  }
  this->reset_state_();
  ESP_LOGI(TAG, "广播已停止");
}

void BLEAdvertiser::step_() {
  if (!this->adv_data_set_) {
    esp_err_t err = esp_ble_gap_config_adv_data_raw(
        const_cast<uint8_t *>(this->adv_.data()), static_cast<uint8_t>(this->adv_.size()));
    if (err == ESP_OK) {
      this->adv_data_set_ = true;
    } else if (this->tries_ % 4 == 0) {
      ESP_LOGW(TAG, "config_adv_data_raw 失败(0x%X)，BLE 栈可能未就绪，重试中", err);
    }
    return;
  }

  if (!this->rsp_data_set_ && !this->rsp_.empty()) {
    esp_err_t err = esp_ble_gap_config_scan_rsp_data_raw(
        const_cast<uint8_t *>(this->rsp_.data()), static_cast<uint8_t>(this->rsp_.size()));
    if (err == ESP_OK) {
      this->rsp_data_set_ = true;
      return;
    }
    if (this->tries_ % 4 == 0) {
      ESP_LOGW(TAG, "config_scan_rsp_data_raw 失败(0x%X)，重试中", err);
    }
    return;
  }

  esp_ble_adv_params_t params{};
  uint32_t itv = this->interval_ms_ / 0.625f;
  if (itv < 0x20) itv = 0x20;
  if (itv > 0x4000) itv = 0x4000;
  params.adv_int_min = static_cast<uint16_t>(itv);
  params.adv_int_max = static_cast<uint16_t>(itv);
  params.adv_type = this->connectable_ ? ADV_TYPE_IND : ADV_TYPE_NONCONN_IND;
  params.own_addr_type = BLE_ADDR_TYPE_PUBLIC;
  params.channel_map = ADV_CHNL_ALL;
  params.adv_filter_policy = ADV_FILTER_ALLOW_SCAN_ANY_CON_ANY;

  esp_err_t err = esp_ble_gap_start_advertising(&params);
  if (err == ESP_OK) {
    this->advertising_ = true;
    ESP_LOGI(TAG, "广播已开始（%s）", this->connectable_ ? "可连接" : "不可连接");
  } else if (this->tries_ % 4 == 0) {
    ESP_LOGW(TAG, "start_advertising 失败(0x%X)，重试中", err);
  }
}

void BLEAdvertiser::loop() {
  if (!this->running_) return;
  const uint32_t now = millis();
  if (!this->forever_ && now >= this->stop_at_) {
    this->stop_adv();
    return;
  }
  if (this->advertising_) return;
  if (now - this->last_try_ < 500 && this->tries_ > 0) return;
  this->last_try_ = now;
  this->tries_++;
  if (this->tries_ > 24) {
    ESP_LOGE(TAG, "12 秒内没能启动广播，检查 esp32_ble: enable_on_boot 是否为 true");
    this->reset_state_();
    return;
  }
  this->step_();
}

void BLEAdvertiser::dump_config() {
  ESP_LOGCONFIG(TAG, "通用 BLE 广播器:");
  ESP_LOGCONFIG(TAG, "  广告内容由运行时服务调用提供（raw / manufacturer / xgimi）");
}

}  // namespace ble_advertiser
}  // namespace esphome
