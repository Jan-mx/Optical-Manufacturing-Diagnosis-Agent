---
doc_id: SIM-STD-EVIDENCE-RETENTION-003
title: 模拟测试证据留存标准
version: "1.0"
category: standard
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [证据留存, 审计, 原始读数, 版本]
---

## 留存范围

每件模拟测试必须留存测试计划版本、工位配置版本、标准版本、设备序列号、通道原始读数、判定结果和操作人员标识。通信错误还需要保留错误码、请求时间与设备日志摘要。

## 版本关系

历史查询必须按当时生效的标准版本解释结果。修改阈值不能改变已经关闭的判定。若发现旧版本记录缺少字段，应标记证据不完整，不能补造数据。

## 排查步骤

1. 打开事件与判定记录，核对版本字段。
2. 检查每个通道是否有原始输入和输出读数。
3. 确认失败与复测记录均未被删除。
4. 对缺失项生成证据缺口清单。
5. 证据不足时按未通过或待复核处理，禁止默认通过。
