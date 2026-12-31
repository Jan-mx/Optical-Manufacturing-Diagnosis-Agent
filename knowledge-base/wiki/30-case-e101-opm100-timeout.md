---
doc_id: SIM-CASE-E101-OPM100-001
title: 案例一 OPM-100 E101 通信超时恢复
version: "1.0"
category: case
manufacturer: SIM-A
device_model: OPM-100
firmware_version: "1.2"
error_code: E101
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [案例, E101, OPM-100, 通信超时]
---

## 现象

模拟工位在通道 3 测试时收到 SIM-A OPM-100 固件 1.2 返回 E101。功率计无读数，接口无 ACK。操作员报告上一轮通道 1 和 2 正常。

## 证据

主机日志显示 10:02:11 发送读取命令，10:02:14 超时。设备日志显示 E101 CMD TIMEOUT。端面检查记录正常，通道映射自检在事件前通过。

## 处理步骤

1. 按 OPM-100 固件 1.2 的 E101 文档确认是通信超时。
2. 检查 USB 模拟适配器，发现连接器未完全锁定。
3. 重新锁定后观察 ACK 恢复。
4. 用受控重试核验原命令，记录新尝试序号。
5. 因这是同一调查中的恢复验证，事件 UUID 沿用；后续重新测试生成新 UUID。

## 结论

根因为接口未锁定。原始 E101 记录和恢复记录均保留，通道 3 使用新测试标识完成复测。
