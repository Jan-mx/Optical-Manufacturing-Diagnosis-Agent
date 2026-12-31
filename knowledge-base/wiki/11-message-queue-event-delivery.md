---
doc_id: SIM-COMM-MQ-DELIVERY-002
title: 模拟事件消息投递与重复处理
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
keywords: [消息队列, 幂等, 事件 UUID, 重试]
---

## 投递约定

模拟事件通过消息队列从工位服务发往业务服务。每个调查事件有事件 UUID。同一 UUID 表示同一原始事件，重试时内容与来源保持一致。新一次测试生成新 UUID，不能用旧事件覆盖新结果。

## 证据与处理

消费者处理前按 UUID 检查是否已成功处理。重复消息不产生新的业务状态变化，但保留到达时间。若相同 UUID 携带不同业务内容，应拒绝处理并告警，不能静默覆盖。

## 排查步骤

1. 从消息头读取 UUID、尝试次数和发送时间。
2. 查询业务表确认 UUID 是否已存在。
3. 对比关键字段是否一致。
4. 一致时按幂等路径返回成功；不一致时进入冲突处理。
5. 记录冲突样例并停止该消息的自动处理。
