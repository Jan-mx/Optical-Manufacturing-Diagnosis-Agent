---
doc_id: SIM-ERR-E101-OPM100-TIMEOUT-001
title: E101 在 SIM-A OPM-100 上表示通信超时
version: "1.0"
category: error_code
manufacturer: SIM-A
device_model: OPM-100
firmware_version: "1.2"
error_code: E101
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [E101, OPM-100, 通信超时, SIM-A]
---

## 适用范围

该条目适用于 SIM-A OPM-100 固件 1.2。错误码 E101 在此型号上表示上位机在配置窗口内未收到设备响应，属于通信超时，不是光功率超量程。

## 典型证据

设备日志会出现“E101 CMD TIMEOUT”，上一条命令没有 ACK。测试主机记录请求时间、超时时间、接口类型和重试计数。若通道功率无读数，同时接口无 ACK，优先检查通信链路。

## 排查步骤

1. 确认设备型号、序列号、固件版本和错误码。
2. 检查通信线缆、接口配置和地址。
3. 查看设备日志中 E101 前的最后一个命令。
4. 用原命令在受控方式下重试一次，记录新尝试序号。
5. 若 ACK 恢复，补充测试稳定性观察。
6. 若仍超时，停止自动重试并隔离设备。

## 关联案例

参考案例文档 SIM-CASE-E101-OPM100-001，其中连接器正常但 USB 模拟适配器松脱导致 E101。
