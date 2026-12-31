---
doc_id: SIM-CASE-E101-OPM200-002
title: 案例二 OPM-200 E101 超量程处理
version: "1.0"
category: case
manufacturer: SIM-B
device_model: OPM-200
firmware_version: "2.0"
error_code: E101
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [案例, E101, OPM-200, 超量程]
---

## 现象

模拟工位在通道 5 测试时收到 SIM-B OPM-200 固件 2.0 返回 E101。接口 ACK 正常，读数被标记饱和。若直接套用 OPM-100 的解释会误判为通信超时。

## 证据

设备日志显示 E101 RANGE OVERLOAD。光源输出检查发现未接入衰减器，模拟输入功率高于该通道当前量程。通道 1 到 4 无异常。

## 处理步骤

1. 先读取厂商、型号、固件版本，再选择 E101 解释。
2. 确认是光功率超量程。
3. 暂停通道 5，保留饱和读数标记。
4. 安装模拟衰减器并检查连接。
5. 使用新事件 UUID 复测全部 8 个通道。
6. 首次失败记录保留，不与复测读数合并。

## 结论

根因为测试路径缺少衰减器。通道 5 复测通过，整件按复测标准记录，首次失败继续保留在审计链中。
