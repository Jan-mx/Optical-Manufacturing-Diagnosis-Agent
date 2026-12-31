---
doc_id: SIM-RULE-OFFLINE-CONFLICT-002
title: 模拟离线多机结果冲突规则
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
keywords: [离线, 多机, 冲突, 覆盖]
---

## 冲突定义

同一测试事件 UUID 在离线多机基础版本中出现不同业务内容时，视为冲突。设备序列号、通道读数、判定结果或版本字段不同都属于冲突。系统必须保留两份候选数据并进入人工复核，不能按到达顺序静默覆盖。

## 处理规则

复核前该事件不产生最终状态。若能通过本地时间、工位记录和完整证据确认其中一份是复制错误，可标记另一份为采纳结果，并保留未采纳数据。

## 排查步骤

1. 按 UUID 找到所有候选记录。
2. 列出字段级差异和来源工位。
3. 核对发送时间、设备日志和操作记录。
4. 无法确认时保持人工复核状态。
5. 采纳结果后记录决策人与依据。
