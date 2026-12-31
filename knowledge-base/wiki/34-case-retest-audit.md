---
doc_id: SIM-CASE-RETEST-AUDIT-005
title: 案例五 通道复测与审计链校验
version: "1.0"
category: case
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [案例, 复测, UUID, 审计链]
---

## 现象

模拟首次测试中通道 7 插损 1.12 dB，超过奇数通道上限 1.05 dB。操作员清洁通道 7 连接器后申请复测。

## 证据

首次记录包含全部 8 个通道原始读数，整件失败。处理记录写明清洁动作和执行时间。复测记录生成新事件 UUID，并引用首次 UUID。

## 处理步骤

1. 核对处理动作与 SPEC2 复测条件。
2. 确认复测生成新 UUID。
3. 检查通道 7 新读数为 0.91 dB，其余通道重新采集。
4. 按同一标准版本判定复测结果。
5. 保留首次失败与复测通过两条记录。

## 结论

首次失败不因复测成功而删除。审计链包含首次 UUID、复测 UUID、处理动作和最终状态，满足证据留存要求。
