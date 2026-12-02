#pragma once

#include "esphome/core/component.h"
#include "esphome/components/esp32_ble/ble_uuid.h"

#include <cstdint>
#include <string>
#include <vector>

namespace esphome {
namespace ble_advertiser {

/// 极米投影仪蓝牙开机 / 通用 BLE 广播。
///
/// 只通过 ESPHome 自己的 BLEAdvertising（esp32_ble 的广播层）改内容，不再直接调用
/// esp_ble_gap_config_adv_data_raw / start_advertising —— Bluedroid 只有一个传统广播实例，
/// 谁都能直接写就会互相当成对方在广播，最后两边都是坏的（esp32_ble_server 网关 + 开机广播）。
class BLEAdvertiser : public Component {
 public:
  /// GATT 服务 B005<phoneId> 的 UUID 尾巴（编译期写入，运行期只需拿来临时摘掉再挂回去）
  void set_phone_id(const std::string &phone_id) { this->phone_id_ = phone_id; }
  /// 投影仪 SN（12 位）。和 phone_id 一起拼成 24 位的 BLE 设备名：phoneId + sn
  void set_tv_sn(const std::string &sn) { this->tv_sn_ = sn; }

  void setup() override;
  void loop() override;
  void dump_config() override;

  /// 任意原始广播数据。只识别其中的 Manufacturer Data(0xFF) 与 16 位服务 UUID，
  /// Flags / 128 位 UUID / scan response 由 ESPHome 统一生成（这是它能和 GATT 网关共存的前提）。
  void advertise_raw(const std::string &adv_hex, const std::string &rsp_hex, uint32_t duration_ms,
                     bool connectable, uint32_t interval_ms);

  /// 厂商自定义数据：Manufacturer Data = company_id + data，可附带一个 16 位服务 UUID
  void advertise_manufacturer(uint32_t company_id, const std::string &data_hex, uint32_t service_uuid,
                              uint32_t duration_ms, bool connectable, uint32_t interval_ms);

  /// 极米投影仪蓝牙开机：company 70 + 00|MAC倒序|FFFFFF|"2CRKTM"，广播期间附带 0x1812
  void advertise_xgimi(const std::string &mac, uint32_t duration_ms, bool connectable, uint32_t interval_ms);

  /// 网关广播（GATT Server）的厂商数据：0x013B + SN。广播空闲时立即生效，广播期间只记下来等结束还原
  void set_gateway_manufacturer(const std::vector<uint8_t> &data);

  /// 只更新投影仪 SN（12 位 ASCII）：会重算 24 位设备名并立刻刷新广播
  void set_gateway_sn(const std::string &sn);

  void stop_adv();
  bool is_advertising() const { return this->active_; }

 protected:
  void begin_(std::vector<uint8_t> manuf, bool xgimi_mode, const std::vector<uint16_t> &extra_uuids,
              uint32_t duration_ms, const char *what);
  void apply_();
  void restore_();

  esp32_ble::ESPBTUUID b005_uuid_() const;
  static bool parse_hex_(const std::string &in, std::vector<uint8_t> &out);
  static bool parse_mac_(const std::string &mac, uint8_t out[6]);

  std::string phone_id_{};
  std::string tv_sn_{};
  /// 投影仪认得的"手机名"：phoneId(12) + sn(12)，24 个字符。投影仪从 scan response 的设备名里取
  std::string gateway_name_{};
  bool name_pending_{false};
  /// GATT 网关广播的厂商数据（0x013B + SN），由 YAML / HA 下发
  std::vector<uint8_t> gateway_manufacturer_{{0x3B, 0x01}};

  std::vector<uint8_t> manuf_{};         // 当前广播的厂商数据（含 company id）
  std::vector<uint16_t> extra_uuids_{};  // 广播期间额外挂上的 16 位 UUID
  bool xgimi_mode_{false};               // 极米开机：临时摘掉 B003 / B005
  bool active_{false};
  bool forever_{false};
  uint32_t duration_ms_{20000};
  uint32_t stop_at_{0};
};

}  // namespace ble_advertiser
}  // namespace esphome
