---
doc_id: SIM-ERR-E401-CHANNEL-MISMATCH-001
title: E401 模拟通道数量不一致
version: "1.0"
category: error_code
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: E401
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [E401, 通道数量, 唯一编号, 配置校验]
---

## 适用范围

该条目适用于模拟测试服务对事件信封的通道数量校验。E401 表示声明通道数量与实际通道编号集合不一致。它属于业务状态校验结果，不等同于 JSON 结构错误。

## 典型证据

事件声明 channelCount 为 8，但实际只提供 7 个唯一通道编号，或出现重复通道号。校验日志会同时记录声明值、实际唯一数量和重复编号。若 JSON 字段类型错误，会先由 Schema 校验失败，不进入 E401 业务判定。

## 排查步骤

1. 查看 Schema 校验结果，确认事件结构是否合法。
2. 读取 channelCount 与 channels 数组。
3. 计算唯一通道号数量并列出重复项。
4. 对照工位映射版本确认缺失通道。
5. 修正配置后重新测试，生成新事件 UUID。
6. 不允许自动删除缺失通道后继续判定整件通过。
