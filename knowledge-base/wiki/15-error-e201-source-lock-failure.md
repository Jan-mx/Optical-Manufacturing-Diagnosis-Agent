---
doc_id: SIM-ERR-E201-SOURCE-LOCK-001
title: E201 模拟光源锁定失败
version: "1.0"
category: error_code
manufacturer: SIM
device_model: OLS-200
firmware_version: "1.1"
error_code: E201
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [E201, 光源, 锁定失败, 稳定性]
---

## 适用范围

该条目适用于模拟光源 OLS-200 固件 1.1。E201 表示光源内部输出锁定失败，输出功率或波长控制未达到稳定状态。

## 典型证据

设备日志出现 E201 与 LOCK FAILED。稳定窗口结束后输出功率仍持续变化。功率计读数连续上升或下降，超过模拟配置的漂移限。

## 排查步骤

1. 核对光源固件版本与错误码含义。
2. 检查预热时间是否满足配置。
3. 断开输出端，用内部状态页查看输出控制。
4. 若空载仍不稳定，隔离光源。
5. 若空载稳定，检查外部负载或线缆引起的反馈异常。
6. 处理后重新执行稳定时间测试并生成新测试标识。
