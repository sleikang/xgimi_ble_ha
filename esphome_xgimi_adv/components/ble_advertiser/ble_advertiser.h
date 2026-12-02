#pragma once

#include "esphome/core/component.h"

#include <cstdint>
#include <string>
#include <vector>

namespace esphome {
namespace ble_advertiser {

/// 通用 BLE 外设广播器（ESP32 作 advertising 端）。
/// 内容全部在运行时由调用方给出，改目标设备 / 改报文都不用重新编译固件。
class BLEAdvertiser : public Component {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;

  /// 任意原始广播数据（adv 与 scan response 都是完整 AD 结构字节）
  void advertise_raw(const std::string &adv_hex, const std::string &rsp_hex, uint32_t duration_ms,
                     bool connectable, uint32_t interval_ms);

  /// 厂商自定义数据：自动拼 Flags + 可选 16 位服务 UUID + Manufacturer Data
  void advertise_manufacturer(uint32_t company_id, const std::string &data_hex, uint32_t service_uuid,
                              uint32_t duration_ms, bool connectable, uint32_t interval_ms);

  /// 极米投影仪蓝牙开机：company 70 + 00|MAC倒序|FFFFFF|"2CRKTM" + 服务 UUID 0x1812
  void advertise_xgimi(const std::string &mac, uint32_t duration_ms, bool connectable, uint32_t interval_ms);

  void stop_adv();
  bool is_advertising() const { return this->advertising_; }

 protected:
  /// duration_ms == 0 表示一直广播到手动停止
  bool start_(const std::vector<uint8_t> &adv, const std::vector<uint8_t> &rsp, uint32_t duration_ms, bool connectable,
              uint32_t interval_ms);
  void reset_state_();
  void step_();

  std::vector<uint8_t> adv_{};
  std::vector<uint8_t> rsp_{};
  uint32_t duration_ms_{20000};
  uint32_t interval_ms_{100};
  bool connectable_{false};

  bool running_{false};
  bool forever_{false};
  bool advertising_{false};
  bool adv_data_set_{false};
  bool rsp_data_set_{false};
  uint16_t tries_{0};
  uint32_t stop_at_{0};
  uint32_t last_try_{0};
};

}  // namespace ble_advertiser
}  // namespace esphome
