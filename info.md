# XGIMI BLE

极米投影仪的蓝牙遥控集成（协议逆向自极米助手 APK）。

**包含**：账号短信登录与设备拉取、广播发现、12 个遥控按键实体、`remote.send_command`、电源开关、蓝牙开机广播、在线/RSSI/连接状态传感器，以及 `send_key` / `wake` / `connect` / `disconnect` 四个服务。

> 注意：极米官方 App 在手机上扮演 BLE 外设（GATT Server），由投影仪主动连手机。Home Assistant 只能做 GATT 中心角色，因此按键控制适用于自身暴露 `0000a000-…` 服务的机型；蓝牙开机需要主机具备广播能力（Linux + BlueZ `btmgmt`）。详见 README 的「重要限制」。
