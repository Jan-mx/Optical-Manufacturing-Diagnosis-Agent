---
doc_id: SIM-INFRA-REDIS-CACHE-003
title: 模拟 Redis 缓存与版本一致性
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
keywords: [Redis, 缓存, 失效, 版本一致性]
---

## 缓存范围

模拟系统只缓存按知识版本、访问范围和查询参数生成的只读结果。缓存键必须包含知识版本，避免新版本知识读到旧结果。

## 失效规则

知识版本切换、内容失效或访问范围撤回时清除相关缓存。清除失败时该版本缓存进入禁用状态，直到人工确认。

## 排查步骤

1. 读取缓存键中的知识版本。
2. 对比数据库当前活动版本。
3. 版本不一致时拒绝返回缓存。
4. 检查失效任务日志。
5. 清理后重新执行固定查询验证。
