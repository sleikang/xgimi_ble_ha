# 通用 BLE 广播器（ESP32 外设角色）+ 极米 GATT 网关

一个组件、四种用法，**内容全部运行时传入**：换设备、换报文、换时长都只调 HA 服务，不用改 YAML、不用重新编译、不用 OTA。

极米开机只是其中一个特例（`xgimi_wake`）。

> **v2（2026.11 版 ESPHome）新增：`esp32_ble_server` GATT 网关**。极米投影仪的蓝牙遥控是「手机当 GATT Server、投影仪当客户端」的模型，ESP32 现在可以扮演这台手机，让蓝牙按键真正可用。原有 4 个广播服务全部保留，用同一份 YAML、同一个节点。

## 为什么需要它

ESPHome 的 `esp32_ble_tracker` / `bluetooth_proxy` 只让 ESP32 当**中心（GATT Client）**：能扫、能连，**不能对外广播**。要对任意设备“以手机身份喊一嗓子”（开门锁、唤醒电视、开机投影仪、模拟 beacon…），必须让 ESP32 当**外设（advertiser）**。这个组件直接调 ESP-IDF 原始 GAP 接口，不依赖 ESPHome 内部 advertising 实现，2024.x～最新版都能编译。

## 四个服务

| 服务 | 用途 | 关键参数 |
| --- | --- | --- |
| `ble_adv_raw` | 指定**完整报文** | `payload`（hex，≤31 字节）、`scan_response`（hex，可空） |
| `ble_adv_manufacturer` | 指定**厂商数据** | `company_id`、`data`（hex）、`service_uuid`（0=不加） |
| `xgimi_wake` | 指定**设备**：极米投影仪开机 | `mac`（任意投影仪蓝牙 MAC） |
| `ble_adv_stop` | 停止广播 | — |

公共参数：`duration`（毫秒，0 = 一直广播到手动停）、`connectable`（是否可被连接，默认建议 false）、`interval`（广播间隔毫秒，30~200 常用）。

HA 里的服务名是 `esphome.<节点名>_<服务名>`，节点名 `esp32-c3-ble-zw` → 下划线：

```yaml
# 极米 RS Pro 2 开机（指定设备：MAC 走参数）
service: esphome.esp32_c3_ble_zw_xgimi_wake
data:
  mac: "60:1D:9D:4A:A7:24"
  duration: 20000
  connectable: false
  interval: 100
```

```yaml
# 任意原始报文（不指定设备，纯广播内容）
service: esphome.esp32_c3_ble_zw_ble_adv_raw
data:
  payload: "02 01 06 03 03 12 18 13 FF 46 00 00 24 A7 4A 9D 1D 60 FF FF FF 32 43 52 4B 54 4D"
  scan_response: ""
  duration: 20000
  connectable: false
  interval: 100
```

```yaml
# 只给厂商数据，flags 与 service uuid 由组件拼（例如某些门锁/电视的唤醒包）
service: esphome.esp32_c3_ble_zw_ble_adv_manufacturer
data:
  company_id: 76          # 0x004C
  data: "0215AA"
  service_uuid: 0         # 0 = 不加 16 位 UUID
  duration: 15000
  connectable: false
  interval: 50
```

```yaml
service: esphome.esp32_c3_ble_zw_ble_adv_stop
```

## 报文格式说明

`ble_adv_raw` 的 `payload` 是**完整 AD 结构**（长度|类型|值 重复），不是裸数据：

```
02 01 06                Flags
03 03 12 18             16 位服务 UUID 0x1812
13 FF 46 00 ...         Manufacturer Data（0x13=19 = 1 类型 + 2 公司ID + 16 数据）
```

解析很宽松：`"020106"`、`"02 01 06"`、`"0x02,0x01,0x06"`、`"02:01:06"` 都行。超过 31 字节自动截断（adv 与 scan response 各 31 上限）。

`ble_adv_manufacturer` 会自己拼 `02 01 06` + 可选 `03 03 xx xx`，厂商段放不下时自动挪到 scan response，保证数据不被截断。

## 极米开机报文（组件内置，与 APK 一致）

APK `BleConfig.buildOpenData(mac)`：`addServiceUuid(0x1812)` + `addManufacturerData(70, {00, MAC 倒序 6 字节, FF FF FF, "2CRKTM"})`。
组件按同样规则生成：

```
02 01 06 | 03 03 12 18 | 13 FF 46 00 | 00 + MAC倒序 + FF FF FF + 2CRKTM
```

MAC `60:1D:9D:4A:A7:24` → `02 01 06 03 03 12 18 13 FF 46 00 00 24 A7 4A 9D 1D 60 FF FF FF 32 43 52 4B 54 4D`（27 字节）。换别的极米型号只改 `mac` 参数。

## 极米 GATT 网关（新增，蓝牙遥控）

极米 App 的蓝牙遥控不是「连投影仪」，而是 **App 自己开 GATT Server**（`BluetoothManager.openGattServer`），投影仪作为 GATT Client 扫到 `B003 + B005<phoneId>` 后主动连上来，App 再用 A010 notify 4 字节键值。所以 HA / 本机适配器当中心连过去永远失败（我们日志里那个「未暴露 A000」）。

这份 YAML 里加了 `esp32_ble_server`，把 ESP32 变成那台手机：

| 角色 | 实现 |
| --- | --- |
| 广播 | `B003` (16 位) + `B005<phone_id>` (128 位) + 厂商数据 `315(0x013B) + 投影仪 SN` |
| GATT 服务 | `A000`：`A010`(读+notify) / `A020`(读+写+notify) / `A030<phone_id>`(读+写+notify) |
| 按键 | A010 notify `int32` 小端 4 字节（0=左 1=右 2=上 3=下 4=确定 5=主页 6=返回 7=音量+ 8=音量- 9=菜单 14=长按菜单 116=电源） |
| 握手 | 连接后 400ms / 1200ms 各发一次 `200` |

### 新增服务

| 服务 | 用途 |
| --- | --- |
| `xgimi_gatt_key` | `code`（整数，必填）+ `sn`（可选，12 位）→ 先同步广播里的投影仪 SN，再 notify 键值 |
| `xgimi_gatt_target` | `sn`（12 位）→ 只同步广播目标，不按键（HA 启动时自动调一次） |
| `xgimi_gatt_handshake` | 重发 200，投影仪连上但没反应时补救 |
| `xgimi_gatt_adv_restore` | 强制恢复网关广播 |

原来 4 个广播服务全部保留，且广播结束后会自动 `advertising_refresh()` 把网关广播还回来（`xgimi_wake` / `ble_adv_*` / `ble_adv_stop` 都带了这个收尾）。

```yaml
service: esphome.esp32_c3_ble_zw_xgimi_gatt_key
data:
  code: 4          # 确定键；电源 116
```

### 要改的值

**都不用改**：

- `phone_id`：12 位十六进制，只代表「这台手机」的身份，随便一个固定值即可。它被编译进 A030 特征与 B005 广播的 UUID，运行期改不了，但投影仪是从广播里学到它的，所以不存在「必须和谁对上」的问题。
- 投影仪 SN：广播里的厂商数据由 HA 集成在启动时（`xgimi_gatt_target`）和每次按键时（`xgimi_gatt_key` 的 `sn` 参数）下发生效，YAML 里的 `substitutions.tv_sn` 只是首次广播的兜底默认值。换投影仪不需要重刷固件。

### 已验证 / 未验证

- 已在本机 ESPHome 2026.11.0 + ESP-IDF 5.5.6 上 **`esphome compile` 完整编译通过**（RAM 43%、Flash 66.6%）。
- GATT 报文与 UUID 全部对照 `BleManager.initServices()`、`BleConfig.buildAdvertiseDataForConnect()` 写的；真机能否被 RS Pro 2 识别需要你 OTA 后看日志 `[xgimi_gatt]`。

## 安装

1. ESPHome 配置目录下建 `components/ble_advertiser/`，放入 `__init__.py`、`ble_advertiser.h`、`ble_advertiser.cpp`。
2. 用新的 `esp32-c3-ble-zw.yaml`（已包含 `external_components`、`ble_advertiser`、`api`、`esp32_ble_server` 四段）。
3. Install → Wirelessly，编译通过后 OTA。日志应出现：

```
[I][ble_advertiser]: 通用 BLE 广播器就绪，等待服务调用
```

调用时：

```
[I][ble_advertiser]: 广播请求: adv=27 字节 rsp=0 字节 时长=20000ms 可连接=否 间隔=100ms
[I][ble_advertiser]: 广播已开始（不可连接）
```

## 注意

- `esp32_ble: advertising: false` 保持即可：`ble_advertiser` 用原始 GAP 接口，`esp32_ble_server` 会自己把 `USE_ESP32_BLE_ADVERTISING` 打开并按引用计数申请广播。
- **广播实例只有一个**：开机广播期间网关广播会暂停，结束后本 YAML 会自动 `advertising_refresh()` 恢复；所以别把 `duration` 传 0 又指望网关同时在线。
- 广播与 `bluetooth_proxy` 的扫描可并存（ESP32-C3 支持同时扫+广播），代理功能不受影响。
- BLE 栈没就绪时 `config_adv_data_raw` 返回 0x3，组件自动每 500ms 重试，最多 12 秒。
- 需要长期循环广播（例如 beacon）就把 `duration` 传 0，再调 `ble_adv_stop` 收工（`ble_adv_stop` 会把网关广播恢复）。
- 若你的 ESPHome 版本把 `api: services:` 换成 `api: actions:` 写法，把 `services:`→`actions:`、`service:`→`action:` 即可，`variables` 与 `then` 不变。
