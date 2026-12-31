---
doc_id: SIM-INFRA-RABBITMQ-RETRY-002
title: 模拟 RabbitMQ 重试与死信约定
version: "1.0"
category: infrastructure
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [RabbitMQ, 重试, 死信, 幂等]
---

## 消息约定

模拟事件消息保留事件 UUID、尝试序号、发送时间和业务摘要。同一 UUID 的重试内容一致。消费者以 UUID 做幂等判断。

## 重试控制

临时错误按有限次数重试。Schema 错误、相同 UUID 内容冲突或授权不足直接进入死信。每次转移记录原因，避免重复告警风暴。

## 排查步骤

1. 读取消息头中的 UUID 和尝试序号。
2. 查询消费者日志确认失败类型。
3. 对幂等重复返回成功，不重复写业务状态。
4. 对冲突消息保留原始载荷并停止自动处理。
5. 处理死信后记录恢复动作。
