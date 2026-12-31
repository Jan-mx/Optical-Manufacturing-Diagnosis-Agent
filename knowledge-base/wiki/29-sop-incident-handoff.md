---
doc_id: SIM-SOP-INCIDENT-HANDOFF-005
title: 模拟异常处理交接 SOP
version: "1.0"
category: sop
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [SOP, 交接, 证据链, 复核]
---

## 交接条件

工位无法在本地处理异常、需要硬件维护或需要人工复核冲突数据时，执行交接。交接前不得删除原始事件或修改判定记录。

## 交接内容

交接单包括事件 UUID、被测件编号、工位、设备序列号、错误码、当前状态、已执行步骤、证据位置和建议处理动作。冲突数据还要列出候选记录和差异字段。

## 处理步骤

1. 生成交接单并保存证据索引。
2. 接收人确认证据可访问。
3. 按建议动作执行并记录时间。
4. 需要复测时生成新测试标识。
5. 处理完成后更新状态，不覆盖历史结论。
