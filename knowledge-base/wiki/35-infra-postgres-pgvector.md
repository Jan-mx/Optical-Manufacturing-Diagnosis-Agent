---
doc_id: SIM-INFRA-POSTGRES-PGVECTOR-001
title: 模拟 PostgreSQL 与 pgvector 基础约定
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
keywords: [PostgreSQL, pgvector, 版本切换, 失效]
---

## 数据组织

模拟知识库按知识版本保存文档、章节和切片记录。向量只允许在同一模型配置和同一维度内比较。不同向量空间不能写入同一活动索引。

## 生效控制

每条记录带 access_scope、effective_from 和 effective_to。查询时先过滤访问范围，再按调查时点过滤有效期。撤权或失效立即影响检索结果，不需要等待下一次重建。

## 排查步骤

1. 核对知识版本与索引版本。
2. 检查源文件哈希与章节锚点。
3. 验证同一 UUID 或切片 ID 是否重复。
4. 检查失效标记是否即时生效。
5. 重建完成后对照旧基线抽检。
