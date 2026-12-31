---
doc_id: SIM-FOUND-CONNECTOR-003
title: 模拟光纤连接端面检查要点
version: "1.0"
category: optical_fundamental
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [光纤连接器, 端面检查, 清洁, 插损异常]
---

## 端面状态与损耗

光纤端面的灰尘、油膜或划痕会抬高插损，也可能造成短时漂移。模拟产线中的检查记录应包含端面检查结果、清洁动作和复测结果。不能在没有端面证据的情况下把插损偏高直接归因于器件本身。

## 排查步骤

1. 记录异常通道两端连接器的位置和编号。
2. 按模拟 SOP 检查端面，区分可清洁污染物与不可修复划痕。
3. 清洁后重新插拔，确认锁定到位，然后复测同一通道。
4. 若复测值回到允收区间，保留清洁前后两组原始数据。
5. 若复测仍偏高，把该通道交给下一层器件分析，并在交接单中保留完整证据链。
