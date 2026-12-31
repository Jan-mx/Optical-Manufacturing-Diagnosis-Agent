---
doc_id: SIM-SOP-CONNECTOR-INSPECT-002
title: 模拟光纤连接器检查 SOP
version: "1.0"
category: sop
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [SOP, 连接器, 清洁, 复测]
---

## 适用场景

本 SOP 用于插损异常、短时漂移或通信正常但读数无效的场景。执行前记录异常通道、连接位置和当前测试标识。

## 检查步骤

1. 断开输入光或关闭模拟源输出。
2. 检查两端连接器端面。
3. 发现污染物时使用允许的清洁工具处理。
4. 检查卡口到位和线缆弯曲半径。
5. 恢复连接后等待稳定时间。
6. 使用新测试标识复测，并保留处理前后证据。

## 停止条件

端面存在不可修复划痕或外壳损坏时停止清洁，直接更换模拟跳线并记录物料编号。不能通过多次复测掩盖硬件损坏。
