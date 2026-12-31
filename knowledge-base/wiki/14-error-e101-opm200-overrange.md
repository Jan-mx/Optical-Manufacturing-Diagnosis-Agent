---
doc_id: SIM-ERR-E101-OPM200-OVERRANGE-001
title: E101 在 SIM-B OPM-200 上表示光功率超量程
version: "1.0"
category: error_code
manufacturer: SIM-B
device_model: OPM-200
firmware_version: "2.0"
error_code: E101
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [E101, OPM-200, 超量程, SIM-B]
---

## 适用范围

该条目适用于 SIM-B OPM-200 固件 2.0。错误码 E101 在此型号上表示输入光功率超过当前量程上限，不是通信超时。不同厂商的相同错误码不能混用解释。

## 典型证据

设备返回 E101 并提示 RANGE OVERLOAD。功率计通道通常显示饱和状态，接口 ACK 正常。测试记录中该通道读数可能被截断或标记无效。

## 排查步骤

1. 确认 SIM-B OPM-200 固件版本为 2.0。
2. 检查错误通道和当前量程配置。
3. 断开输入或降低模拟输入功率，观察是否恢复。
4. 检查光源输出、衰减器和被测件连接是否错误。
5. 选择更高量程前必须确认设备允许的操作。
6. 恢复后使用新测试标识复测，不覆盖首次错误证据。

## 关联案例

参考案例文档 SIM-CASE-E101-OPM200-001，其中误接未衰减模拟源造成通道 5 饱和。
