---
doc_id: SIM-COMM-TIMEOUT-001
title: 模拟设备通信超时调查
version: "1.0"
category: communication
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [通信超时, 命令重试, 时间戳, 接口]
---

## 常见原因

通信超时可能来自接口松脱、模拟设备忙、命令响应窗口不足或测试主机资源占用。判定原因时必须同时记录请求时间、超时时间、重试次数和设备返回的错误码。只有错误码而缺少请求上下文不足以定位问题。

## 排查步骤

1. 检查物理连接和接口配置。
2. 查看设备是否正在执行上一个命令。
3. 对同一命令做一次受控重试，保留原请求标识。
4. 比较超时前后主机负载与日志时间差。
5. 若多次超时，隔离设备并交由维护人员处理。

## 证据要求

受控重试沿用原事件 UUID 的业务标识时，必须保留新尝试序号。复测或重新开始调查则使用新标识，避免把两次独立测试混成一次。
