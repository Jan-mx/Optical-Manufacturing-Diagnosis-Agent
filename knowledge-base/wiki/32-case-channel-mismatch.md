---
doc_id: SIM-CASE-CHANNEL-MISMATCH-003
title: 案例三 通道声明与明细不一致
version: "1.0"
category: case
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: E401
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [案例, E401, 重复通道, 缺失通道]
---

## 现象

模拟事件声明 channelCount 为 8，但 channels 明细包含 1、2、2、3、4、5、6、7。唯一通道只有 7 个，通道 2 重复，通道 8 缺失。

## 证据

业务校验返回 E401，记录声明值 8、实际唯一值 7、重复编号 [2]。Schema 校验通过，说明字段类型和数组结构合法，问题在业务状态完整性。

## 处理步骤

1. 区分 Schema 校验和业务校验，确认 E401 属于后者。
2. 停止整件判定，不按 7 通道比例折算。
3. 读取工位映射版本，确认通道 8 未采集。
4. 检查光开关端口 8 的模拟跳线。
5. 修正配置后重新测试全部 8 个通道，生成新 UUID。

## 结论

根因为通道 8 采集任务未下发。原始 E401 事件保留为证据，不得删除缺失通道后伪装通过。
