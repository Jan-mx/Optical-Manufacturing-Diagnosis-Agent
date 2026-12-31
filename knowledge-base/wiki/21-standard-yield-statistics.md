---
doc_id: SIM-STD-YIELD-STATISTICS-004
title: 模拟通道良率统计口径
version: "1.0"
category: standard
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [良率, 统计口径, 通道, 复测]
---

## 统计口径

首次测试良率以首次完整事件的整件结果为分母。通道良率按每个唯一物理通道分别统计。复测成功只更新复测统计，不把首次失败从首次良率中移除。

## 分组规则

按标准版本、工位、设备型号和日期分组。不同允收区间不能合并计算。缺失通道的整件计入不通过，同时把对应通道计入缺失统计。

## 排查步骤

1. 确认事件是否为首次完整测试。
2. 排除因 Schema 错误未进入业务校验的事件，并单独统计。
3. 按通道号展开通道级结果。
4. 校验各分组的分母与明细数一致。
5. 复测结果单独列示，避免重复分母。
