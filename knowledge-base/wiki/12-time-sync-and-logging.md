---
doc_id: SIM-COMM-TIME-SYNC-003
title: 模拟工位时间同步与日志关联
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
keywords: [时间同步, 日志, 排序, 时间戳]
---

## 时间口径

所有模拟记录使用 UTC 时间戳。工位本地时间与服务端时间偏差应控制在模拟配置允许范围内。调查开始时间、测量时间和事件发送时间必须能按同一时区比较。

## 排查步骤

1. 读取事件中的开始与结束时间。
2. 与服务端接收时间比较，判断是否倒挂。
3. 检查工位时间同步状态。
4. 若倒挂小于配置容差，记录偏差并继续分析。
5. 若偏差较大，暂停自动统计并先完成时间校正。

## 证据要求

日志关联需要相同序列号或事件 UUID。禁止只按文件名顺序推断先后关系。时间修正记录应保留修正前后的偏差值。
