# XGIMI BLE · 极米投影仪 Home Assistant 集成

把极米助手 App 里与投影仪的通讯能力做成 HACS 可安装的自定义集成：账号登录、局域网 TCP 遥控、蓝牙遥控（含 ESP32 GATT 网关）、蓝牙开机、状态回读。两条通道并存，按键优先走局域网，不通时回落蓝牙。

![logo](custom_components/xgimi_ble/brand/icon.png)

## 支持功能

### 设备接入

| 能力 | 说明 |
| --- | --- |
| 极米账号登录 | 手机号 + 短信验证码；登录后自动拉取「名下 + 家人共享」的设备，并带出蓝牙地址、内网 IP、TCP 端口 |
| 蓝牙自动发现 | 按厂商 ID `316`、服务 `0000b002-…`、名称 `XGIMI*` 自动发现并添加 |
| 手动添加 | 已知蓝牙地址或内网 IP 时直接填 |

### 遥控与状态

| 能力 | 说明 |
| --- | --- |
| 局域网通道 | TCP `13145` 长连接（`FF FF E0 4A` 帧 + JSON），30 秒心跳；老机型自动回落 UDP `16735` 明文按键 |
| 蓝牙通道 | GATT 客户端；仅适用于自身暴露 `A000` 服务的机型，极米投影仪一般需要用下面的 ESP32 网关 |
| 遥控按键 | 左 / 右 / 上 / 下 / 确定 / 主页 / 返回 / 菜单 / 设置 / 音量± / 电源 |
| 遥控器实体 | 标准 `remote` 实体「遥控器」：`turn_on` 走蓝牙开机广播，`turn_off` 发电源键，`send_command` 接受按键名与电视类命令别名（`DPAD_UP`、`KEY_HOME`、`DirectionUp` 等），方便第三方遥控卡片直接绑定 |
| 电源开关 | 开机走蓝牙广播（本机或 ESP32），关机跟随控制协议 |
| 音量 / 亮度 | 音量滑杆上限跟随设备上报；亮度是**光机亮度百分比**（0-100%，下发换算成设备 1-10 档，`action 47000`），当前值由 `50024 key=pictureLight` 回读（功能清单里该键标 `1=10`） |
| 模式下拉 | 图像模式（观影/自定义/游戏/办公/足球/AI画质）、声音模式（观影/音乐/AI音效/K歌/体育）、投影方式（正装正投/吊装正投/正装背投/吊装背投）、3D（关闭/左右/上下/转2D）、光源模式（标准/冷色/护眼/自定义）——选项名称和下发取值都从设备 50022 功能树读出 |
| 其它开关 | 静音、音乐模式 |
| 动作按钮 | 梯形校正、自动校正、关闭光机、休眠、重启、截图、清缓存、应用列表、变焦界面 |
| 状态传感器 | 蓝牙在线 / 已连接、局域网已连接、信号强度、最后按键、协议回传、控制通道 |
| 状态回读 | 每 30 秒随心跳查一次设备信息与状态，音量与模式变化自动同步 |
| 服务 | `send_key`、`send_command`（30+ 条指令，含文字、语音、打开应用、原始报文）、`get_state`、`wake`、`connect`、`disconnect` |

### 控制协议与可用性

页面上有一个**`控制协议`**下拉，选择会记住：

| 选项 | 行为 |
| --- | --- |
| 自动（局域网优先） | 默认。按键先走 TCP，不通再回落蓝牙；仅局域网指令只走 TCP |
| 局域网 (TCP) | 全部只走 TCP，失败直接报错，不偷偷回落 |
| 蓝牙 (BLE) | 全部只走蓝牙（本机适配器或 ESP32 网关） |

设备离线时**只保留「电源」可点**（开机走广播，不需要设备在线），其余遥控、音量、亮度、模式、动作按钮变灰；设备恢复上线后 30 秒内心跳会重新点亮。每个实体属性里都有 `支持协议`、`当前控制协议`、`最近一次通道`，可以确认实际走的是哪条路。

## 安装说明

### 前置条件

- Home Assistant 已启用 `bluetooth` 集成（本机适配器或 ESPHome Bluetooth Proxy 均可），`bleak` 依赖随 HA 自带；
- 局域网通道不需要蓝牙适配器，只要 HA 与投影仪在同一网段；
- 蓝牙开机需要主机具备 BLE 广播能力（Linux + BlueZ `btmgmt`），否则请配 ESP32 网关（见下）。

### 安装集成

1. HACS → 集成 → 右上角「自定义仓库」→ 填本仓库地址，类别选 **Integration**；
2. 搜索 `XGIMI BLE` 安装，重启 Home Assistant；
3. 设置 → 设备与服务 → 添加集成 → `XGIMI BLE`，三种入口任选：极米账号登录 / 蓝牙广播选择 / 手动输入地址。

### 集成选项

设置 → 设备与服务 → `XGIMI BLE` → **配置**：

| 字段 | 填什么 |
| --- | --- |
| 配对授权码 | 投影仪屏幕上弹出 4 位码时填这里（局域网首次连接用） |
| 开机服务 | HA 服务名，例如 `esphome.<节点名>_xgimi_wake`；留空 = 用本机 `btmgmt` 广播 |
| 开机服务参数 | JSON，默认 `{"duration": 20000, "connectable": false, "interval": 100}`，会自动补上本机蓝牙地址；填 `{}` 表示不传参数 |
| 蓝牙网关按键服务 | 例如 `esphome.<节点名>_xgimi_gatt_key`；填了之后蓝牙模式下的按键走 ESP32 网关 |
| 网关广播目标 SN | 网关广播里要匹配的投影仪序列号；**留空自动用当前设备的序列号**，一般不用填 |

开机服务调用失败时会记一条 warning 并回落本机广播，不会把开关卡住。

### ESP32 固件（`esphome_xgimi_adv`）

极米 App 的蓝牙遥控是「手机当 GATT Server、投影仪主动连手机」，所以要用一块 ESP32 扮演这台手机，蓝牙遥控才真正可用。仓库里的 `esphome_xgimi_adv` 就是这份 ESPHome 配置，一份固件同时提供两组能力：

| 类型 | 内容 |
| --- | --- |
| 广播服务（原有，保留） | `ble_adv_raw`（原始报文）、`ble_adv_manufacturer`（厂商数据）、`xgimi_wake`（极米开机）、`ble_adv_stop`（停止广播）；报文与时长全部运行期传参，换设备不用重编译 |
| GATT 网关 | `esp32_ble_server` 复刻 App 的 `A000` 服务（`A010` 读+通知 / `A020` 读写 / `A030<phone_id>` 读写）；广播只放 `B003`，身份靠 **24 位 BLE 设备名**（`phone_id`(12) + `SN`(12)）传给投影仪 |
| 网关服务 | `xgimi_gatt_key`（下发键值，可带 SN）、`xgimi_gatt_target`（只同步广播目标 SN）、`xgimi_gatt_handshake`（补发握手）、`xgimi_gatt_adv_restore`（恢复网关广播） |

使用步骤：

1. 把 `esphome_xgimi_adv` 里的 YAML 与 `components/ble_advertiser/` 放进 ESPHome 配置目录，按自己的 WiFi、API 密钥改好；
2. ESPHome 编译并 OTA（ESP32-C3 固件约 1.2 MB，Flash 占用约 67%）；
3. 集成选项里填 `esphome.<节点名>_xgimi_gatt_key`，把 `控制协议` 切到「蓝牙 (BLE)」。

说明：

- 固件里的 `phone_id` 是「这台手机」的身份，编译进 `A030<phone_id>` 特征和广播设备名，任意固定 12 位十六进制即可，**不需要改**；
- 投影仪只认 **24 字符 BLE 设备名 = `phone_id`(12) + SN(12)**（它的 `dealConnectEvent` 靠名字拆出两者，`B005` 128 位 UUID 在 scan response 里放不下）。所以网关态广播只放 `B003`、不带厂商数据；`B005<phone_id>` 服务特征仍然保留（连上后投影仪靠 `A030` 校验 phoneId），只是不参与广播；
- 设备名由集成自动下发（启动时一次、每次按键带上 SN 自愈），YAML 里的 `tv_sn` 只是首次广播兜底，换投影仪不用重刷固件；
- 开机广播与网关广播共用同一个广播实例，`xgimi_wake` 结束后会自动恢复网关广播；
- 判断是否连上：ESP32 日志出现「收到连接，已发握手 200」即表示投影仪认了这台网关；连上但按键无反应时调一次 `xgimi_gatt_handshake`。

### 配合 grid-remote-card 仪表盘卡片

[`grid-remote-card`](https://github.com/thecodingdad/grid-remote-card) 是按 item 拼装的通用遥控卡片，预设里的按键统一走 `remote.send_command`，所以本集成的「遥控器」实体可以直接挂上去。

**最省事的用法**：卡片选「Android TV」或任意 `remote` 类预设 → 把目标实体改成本集成的 `remote.<设备>_yao_kong_qi`，方向键、确定、主页、返回、菜单、音量、静音、电源这些常见键都能直接用；数字键、频道键、彩色键投影仪本身没有对应能力，按下会记一条 warning 并忽略，不会让整张卡片报错。

遥控器实体支持的命令名（大小写、下划线不敏感）：

| 动作 | 可用命令 |
| --- | --- |
| 方向 | `UP` / `DOWN` / `LEFT` / `RIGHT`、`DPAD_UP`…、`DirectionUp`…、`KEY_UP`… |
| 确定 | `OK` / `ENTER` / `SELECT` / `CONFIRM` / `DPAD_CENTER` |
| 主页 / 返回 / 菜单 | `HOME` / `BACK` / `RETURN` / `MENU` / `ACTION_MENU` / `KEY_GUIDE` |
| 音量 / 静音 | `VOLUME_UP` / `VOLUME_DOWN` / `KEY_VOLUP` / `KEY_VOLDOWN` / `MUTE` |
| 电源 | `POWER` / `POWER_OFF` / `TOGGLE` |
| 播放类（就近映射） | `PLAY` / `PAUSE` → 确定；`REWIND` / `PREVIOUS` → 左；`FF` / `NEXT` → 右 |

也可以不依赖预设，自己按元素绑：

| 卡片元素 | 绑定方式 |
| --- | --- |
| `dpad` / `button` | `perform_action: remote.send_command`，`target: remote.<设备>_yao_kong_qi`，`data: {command: DPAD_UP}` |
| `button`（梯形校正、重启、截图、休眠等） | `perform_action: xgimi_ble.send_command`，`data: {command: auto_keystone/reboot/screenshot/dormant/...}` |
| `slider`（音量、亮度） | `entity_id: number.<设备>_yin_liang` / `..._liang_du`；`min` / `max` / `step` 由实体属性自动带入 |
| `entity`（电源、静音、音乐模式） | `entity_id: switch.<设备>_...`，自动按开/关换色 |
| `source`（图像 / 声音 / 投影 / 3D 模式） | `source_entity: select.<设备>_...`，选项自动读出 |
| `label` | 任意文字，可写 Jinja，例如显示当前音量 |

注意：`media` 类型需要 `media_player` 实体，本集成不提供。

仓库里的 [`dashboard/grid-remote-card.yaml`](dashboard/grid-remote-card.yaml) 是一份可直接粘贴的完整卡片（3×9 布局、方向键、开关、双滑杆、模式弹窗），把 `<device>` 换成自己的实体前缀即可。

## 使用声明与规范

1. **仅限个人学习与自用测试**。本集成是非官方项目，与极米（XGIMI）公司无关，未获任何授权或背书；请勿用于商业部署、批量控制或对外提供服务。
2. **协议来自对公开 App 的逆向分析**，可能与官方服务条款冲突，也可能因 App 或固件升级而失效。使用前请自行评估风险，一切后果由使用者承担。
3. **不提供任何担保**。作者不对设备故障、数据丢失、账号异常、保修失效等任何直接或间接损失负责；正式环境请先在非关键设备上验证。
4. **账号与凭据只保存在本地**。登录信息仅写入 Home Assistant 的配置条目，不会上传到任何第三方；请自行保管好备份，不要提交到公开仓库。
5. **刷写 ESP32 固件有风险**。OTA 前请确认供电与网络稳定，自行承担刷坏、变砖等后果。
6. 代码以 MIT 许可证发布，可自由修改；再分发时请保留许可证与免责声明，并注明来源。

MIT License.

