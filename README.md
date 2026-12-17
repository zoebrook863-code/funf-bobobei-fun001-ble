# FUNF 啵啵贝 FUN-001 · Windows 本机蓝牙与 MCP 控制

通过 **Windows 本机蓝牙** 控制 FUNF FUN-001 非 Pro 设备，提供 PowerShell、stdio MCP，以及可选的认证 HTTP MCP。

> **重要风险**
>
> 单台实测设备在 BLE 断链后持续动作，观察至断链后约10秒仍在运行，最后通过物理关机停止。软件停止依赖进程存活、可用的蓝牙链路和成功写入。使用者需要能立即触及设备电源键。初次验证请取下设备、放在桌面进行。完整边界见[安全与实测范围](docs/SAFETY.md)。

## 本次更新

- 常态许可按需连接。电脑蓝牙可一直开启，待机时手机 App 和机身按键可正常使用。
- 定时任务按已观察的请求耗时预留尾段写入预算，修正剩余期限过短时继续发送非零指令的问题。
- 失败回执分别提供执行与清理诊断，停止帧应答单独记录，便于解释结果未知。
- 脱敏故障日志保存在本机受限目录并限量轮转。
- 常态许可支持从本机私有配置加载三路强度上限和模式列表。
- 登录控制台默认隐藏运行，使用startup-show和startup-hide按需显示或隐藏。
- 强度使用0–100整数编码，0表示停止。模式1–4选择波形预设，实际输出受本机许可限制。

## 目录

```text
fun001.ps1       PowerShell 统一入口
src/             控制服务、BLE 与 MCP 实现
scripts/         登录启动与可选连接脚本
docs/            使用指南、协议、风险与致谢
tests/           假设备回归测试
requirements/    依赖清单
examples/        通用配置示例
tools/           发布前隐私检查
licenses/        第三方许可证
```

## 架构

```text
PowerShell 或本机 MCP 客户端
             │
       本机控制服务
             │
   Windows BLE 适配器
             │
    附近的 FUN-001 设备
```

BLE 连接始终由设备旁的 Windows 电脑持有。电脑和设备需要保持在线，并处于有效蓝牙范围内。可选远程 MCP 将请求转发到这台电脑，远端服务器承担认证转发用途。运行时控制路径使用电脑蓝牙，手机可用于首次只读查看本人设备地址。

## 支持与验收

| 项目 | 软件支持与实测边界 |
| --- | --- |
| 平台 | Windows，Python 3.11，支持 BLE Central 的适配器 |
| 设备 | FUNF FUN-001 非 Pro，单台设备的证据与观察 |
| 通道 | suction、vibration、electric，按本人授权限制 |
| 模式与强度 | 编码模式1–4、强度0–100，实际值受本机上限约束 |
| 已观察动作 | 震动模式1/值1、吸吮模式1/值1，以及两路各模式1/值1、电流0的一次短时组合 |
| 待验收 | 其他固件与设备、其他模式、较高强度、电流非零、长时间运行 |
| 状态证据 | 软件目标、ATT应答和人工物理观察分别记录 |

模式标签来自 App 资源分析，波形时序和实际物理强度尚待测量。最低非零编码也需要现场验收。

## 从空目录安装

在下载或克隆后的项目目录打开 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\fun001.ps1 bluetooth-check
.\fun001.ps1 setup
```

setup 隐藏输入本人设备的完整 BLE 地址，将绑定保存到仅当前用户可访问的 private 目录。绑定步骤只保存地址。地址可通过本人官方 App 或 nRF Connect 的只读扫描获得，步骤见[只读设备发现](docs/READONLY_BLE_GUIDE.md)。

设备放在桌面并开机，结束手机上占用设备的连接，然后启动控制台。

```powershell
.\fun001.ps1 control
```

初始授权状态为关闭。在 FUNF 控制台输入 grant，按提示确认现场条件，可建立震动模式1、上限1的临时授权。临时授权最长20分钟。

```text
grant
status
stop
quit
```

详细参数、单路与组合语义见[控制指南](docs/CONTROL_GUIDE.md)。

## MCP

本机 stdio MCP 由客户端启动以下程序，BLE 仍由单独运行的控制服务持有。

```powershell
.\.venv\Scripts\python.exe -B .\src\fun001_mcp.py
```

工具包含 status、project_status、project_audit、set_intensity、set_state、run_seconds、run_state_seconds、heartbeat、stop、emergency_stop、release_control，共11项。

定时输出使用 run_seconds 或 run_state_seconds，单次1–300秒，完成后尝试归零。普通设置的 TTL 最大1秒。本机许可决定通道、模式和强度上限，MCP按该范围执行。

客户端配置与认证 HTTP 入口见[HTTP MCP说明](docs/HTTP_MCP_GUIDE.md)。HTTP地址由使用者自行部署认证转发后获得。

## 常态许可与登录自启动

设备所有者可在控制台输入 permit，阅读并确认持久许可设置。首次安装的预设为吸吮、震动各模式1/上限1，电流上限0，初始许可关闭。已保存的许可可配置三路各自的强度上限与模式列表，步骤见[自定义常态许可](docs/CONTROL_GUIDE.md#自定义常态范围)。该许可跨服务重启保存，以本人撤销结束。待机和查询状态时，电脑端不扫描或连接设备。收到符合许可的非零控制请求后，本机服务连接并先归零，操作结束归零后释放蓝牙。

| 命令 | 效果 |
| --- | --- |
| stop | 归零并释放蓝牙，下一次有效指令可按需连接 |
| revoke | 归零并持久撤销常态许可 |
| MCP emergency_stop / release_control | 归零并持久撤销常态许可 |
| permit | 本机确认后开启或恢复常态许可 |

未确认输出会暂停自动恢复，需要本人检查并物理关机后在本机恢复。每条动作的期限和看门狗独立生效。

```powershell
.\fun001.ps1 startup-install
.\fun001.ps1 startup-status
.\fun001.ps1 startup-show
.\fun001.ps1 startup-hide
.\fun001.ps1 startup-disable
```

登录启动项默认以隐藏窗口运行本机控制台。需要交互管理时执行startup-show，完成后执行startup-hide。control-status可直接查询运行状态。HTTP凭据已初始化时启动网关，私人隧道配置存在时启动可选连接通道。进程退出后按配置重试。具体流程见[启动说明](docs/STARTUP_GUIDE.md)。

旧版用户更新代码后，可运行startup-install刷新登录启动项。已有管理窗口可用startup-hide隐藏。需要修改或恢复许可时，先用startup-show打开窗口，再按本机提示操作。

## 结果未知与诊断

定时秒数是正常运行时的目标，写入失败或链路异常可使任务提前结束。进入未知锁存后，程序暂停许可并尝试归零，现场按[安全说明](docs/SAFETY.md)处理设备。

status中的failure提供受控原因标签、执行阶段、分片位置和耗时，last_stop_outcome与last_stop_failure记录补发停止的结果。定时回执通过execution_failure和zero_failure分别提供执行与清理诊断。unknown与停止帧应答需要分层判读，物理停止仍依靠现场观察。日志路径为private/control/failures.log。

末段时序修复经假设备回归和单台设备的最低档桌面复测。升级后重新加载本机控制服务和 HTTP MCP 网关，常驻 stdio 客户端也需要重新连接。恢复许可按本机现场确认流程完成。相关含义见[控制指南](docs/CONTROL_GUIDE.md#故障诊断)。

## 测试

```powershell
.\fun001.ps1 test
```

测试使用假设备、临时运行目录和回环端口，覆盖协议、授权、时限、并发急停、未知结果、常态许可、MCP传输和安装配置。软件测试结果与硬件物理验收分别统计，见[测试说明](docs/TESTING.md)。

## 参考与致谢

- FUNF Pro 中继架构、授权与停止流程的参考来源。[zaoan0/funf-pro-relay](https://github.com/zaoan0/funf-pro-relay)
- SVAKOM BLE 逆向与本机 Python 中继方法的参考来源。[vickyldr/svakom-ble-ai](https://github.com/vickyldr/svakom-ble-ai)
- SVAKOM 控制示例，其 README 同时引用了上一项目。[daningzi50-hub/svakom-sl278h-ble](https://github.com/daningzi50-hub/svakom-sl278h-ble)

本项目面向 FUN-001 非 Pro，协议编码依据该型号的本地 App 与通信证据复核，详见[协议说明](docs/PROTOCOL.md)。参考范围和许可记录见[第三方说明](docs/THIRD_PARTY_NOTICES.md)。

## 许可证与私人数据

本项目采用 [MIT License](LICENSE)，署名为项目贡献者。

公开文件清单包含实现、测试、通用示例和文档。设备绑定、凭据、个人服务器配置、运行日志和抓包保存在受限 private 目录。提交前运行隐私检查，按[安全说明](SECURITY.md)处理问题报告。
