---
doc_id: SIM-SOP-OPM-DAILY-CHECK-001
title: 模拟光功率计每日检查 SOP
version: "1.0"
category: sop
manufacturer: SIM
device_model: OPM-100
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [SOP, 每日检查, OPM-100, 稳定性]
---

## 检查条件

每日批量测试前执行本 SOP。环境温度记录在模拟允许范围内，设备预热时间满足配置，连接线缆和端面已完成目视检查。

## 检查步骤

1. 记录设备序列号、固件版本和日期。
2. 执行通道自检，确认通道编号唯一且全部响应。
3. 接入模拟基准源，等待稳定窗口结束。
4. 逐通道记录原始读数。
5. 与模拟允差比较，全部通过后开放批量测试。

## 异常处理

任一通道超差时暂停该工位。检查端面、线缆和基准源。处理后重新执行本 SOP。若仍失败，隔离设备并填写维护工单。
