---
doc_id: SIM-RULE-RETEST-UUID-003
title: 模拟重试与复测标识规则
version: "1.0"
category: business_rule
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [重试, 复测, UUID, 审计]
---

## 标识规则

同一事件的消息重试沿用原事件 UUID，并增加尝试序号。复测是新的测试动作，必须生成新事件 UUID。新 UUID 不能引用旧 UUID 的通道读数作为本次原始读数。

## 审计要求

复测记录应包含首次事件 UUID，用于业务关联。重试记录应包含原 UUID、尝试序号和发送时间。若同一 UUID 内容变化，按冲突处理，不允许覆盖。

## 排查步骤

1. 判断动作是消息重试还是测试复测。
2. 消息重试时核对原 UUID 与内容一致性。
3. 复测时确认新 UUID 已生成。
4. 检查原始读数没有从旧记录复制。
5. 保存完整关联链后提交审计。
