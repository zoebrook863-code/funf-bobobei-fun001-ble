# 控制指南

## 临时授权

在本机授权控制台执行 grant，完成现场提示后默认授权震动、模式1、上限1，最长20分钟。可用命令如下。

| 命令 | 用途 |
| --- | --- |
| functions | 查看通道、模式与编码范围 |
| grant | 默认临时授权 |
| grant 功能 模式 上限 | 选择临时功能、模式与强度上限 |
| grant3 吸吮上限 震动上限 电流上限 [模式或all] | 选择临时组合授权 |
| level 强度 [秒数] [模式] | 当前功能的定时输出 |
| state JSON [秒数] | 完整三路目标的定时输出 |
| status | 查看当前许可、链路、目标和结果 |
| stop | 全停并结束当前会话 |
| revoke | 全停并持久撤销常态许可 |
| quit | 结束当前控制服务 |

未验收配置需要额外本机确认，验收条件见[安全说明](SAFETY.md)。

## 常态许可

permit 在本机明确确认后保存常态许可。首次安装预设为 suction、vibration 各模式1/上限1，electric 上限0。已保存的本机许可支持三路自定义范围。许可跨重启保存，直到本人撤销。空闲时让出蓝牙。收到符合许可的非零指令后才连接，并先执行归零屏障。手机 App 占用设备时，先从手机断开再用电脑控制。

输出结果未知时进入暂停状态。本人先物理关机处理，再按控制台提示确认恢复。MCP的 emergency_stop 和 release_control 会持久撤销该许可。

收到归零应答或执行 `stop` 后，服务释放蓝牙。待机时 `status` 返回供下一次指令使用的 `session_id`，此时 `standing_on_demand` 为真，`link_connected` 和 `authorization_active` 为假。MCP 客户端可直接使用这个标识发起控制，首次连接时间单独计算，操作结束后请用新的 `status` 取得下一次会话标识。

## 自定义常态范围

许可文件位于private/standing-control/permission.json，由本机控制服务管理。首次使用时先通过控制台permit完成现场确认并生成许可。调整范围前，在控制台输入quit，等待服务正常退出，再编辑该文件中的channels对象。

每路保留cap和modes两个字段。cap是0–100整数，modes是1–4中的非空、不重复整数列表。三路键分别为suction、vibration、electric。以下是channels对象的通用结构示例。

```json
{
  "suction": {"cap": 1, "modes": [1]},
  "vibration": {"cap": 1, "modes": [1]},
  "electric": {"cap": 0, "modes": [1]}
}
```

仅调整channels中的上限与模式。保留version、enabled、output_pending和suspended_reason等已有字段，未知输出与异常退出按恢复流程处理。重新启动控制服务后，它会严格校验保存的配置。使用status核对standing_channels，连接并完成归零后，authorized_channels显示实际会话范围。授权范围的扩大需要对应的现场验收，已有实测范围见安全说明。

## MCP目标语义

set_state 和 run_state_seconds 接受完整目标，省略的通道归零。set_intensity 更新单路并保留其他路当前目标，活动会话中省略 `function` 且 `level` 为 0 时执行全停。待机时直接调用 `stop` 可以保持设备断开。

模式范围1–4，强度编码0–100，每路按本机许可上限钳制。直接调用set_intensity/set_state时使用新的幂等key，相同key绑定相同内容，ttl满足0 < ttl <= 1。定时工具自行生成内部key，run_seconds/run_state_seconds的seconds为1–300。

以下是传给 run_state_seconds 的结构示例。会话标识需从 status 获取，实际输出由本人授权和现场验收范围决定。

```json
{
  "session_id": "<current-session>",
  "state": {
    "suction": {"level": 1, "mode": 1},
    "vibration": {"level": 1, "mode": 1},
    "electric": {"level": 0, "mode": 1}
  },
  "seconds": 1
}
```

applied_state表示执行阶段的最近一次应答目标，最终state对应清理结果。execution_outcome和zero_outcome分别记录执行与归零结果。unknown需要现场处理。定时截止时由看门狗先完成归零的情况会标明resident_command_ttl_stop。

## 故障诊断

未知输出时先物理关机处理设备，再按本机permit提示恢复。status中的failure包括cause、exception_type、phase、frame_index、elapsed_ms、stop_requested及该次清理的stop_outcome和stop_failure。原因使用受控标签，驱动原始文本按脱敏边界处理。

last_stop_outcome与last_stop_failure记录最近一次停止尝试。未知锁存下总体outcome仍为unknown，需要分别查看执行失败和停止应答。停止帧得到ATT应答后，物理停止仍需现场观察确认。

run_seconds和run_state_seconds回执的execution_failure与zero_failure分别描述执行及清理。定时末段剩余时间低于观察到的请求耗时预算时，转入等待和归零清理。系统调度或新的链路异常仍可能导致超时或提前结束。

受限日志位于private/control/failures.log，记录时间和脱敏原因，单文件最大256KiB，保留一份轮转备份。共享故障材料前按安全说明复核。
