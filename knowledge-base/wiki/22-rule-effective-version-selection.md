---
doc_id: SIM-RULE-EFFECTIVE-VERSION-001
title: 模拟规则版本生效选择规则
version: "1.0"
category: business_rule
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [生效版本, 业务规则, 有效期, 调查时点]
---

## 选择规则

业务规则按调查时点选择生效版本。若同一规则标识存在多个版本，只能选择 effective_from 小于等于调查时点，且 effective_to 为空或大于调查时点的版本。若同一时点匹配多个版本，必须由人工澄清，不能自动选择最新。

## 证据要求

判定记录保存规则标识、规则版本、调查时点和匹配到的生效区间。历史复查使用当时调查时点重新匹配，不使用当前版本回填旧结果。

## 排查步骤

1. 确定调查时点的 UTC 时间。
2. 查询规则版本清单并按区间过滤。
3. 若命中一个版本，记录版本号。
4. 若命中多个版本或无版本，停止自动判定。
5. 人工澄清后把决策写入审计记录。
