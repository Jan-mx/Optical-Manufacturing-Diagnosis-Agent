---
doc_id: SIM-STD-SPEC2-RETEST-002
title: 模拟 SPEC2 复测执行标准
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
keywords: [SPEC2, 复测, 通道级, 原始证据]
---

## 适用范围

本模拟标准 SPEC2 规定失败通道的复测方式。复测只针对失败或缺失通道时，也必须重新确认全部通道存在。复测是新的测试动作，生成新的测试标识和事件 UUID。

## 执行条件

复测前必须说明处理动作，例如清洁连接器、修正映射或重新插拔。没有处理动作的立即复测只能作为稳定性观察，不能替换首次失败结果。

## 证据要求

复测记录保留首次测试标识、复测标识、处理动作、执行者、全部通道原始读数和新的判定结果。首次失败记录与复测记录都要保留，不允许删除或覆盖。

## 排查步骤

1. 审核首次失败证据和处理动作。
2. 确认复测工位使用相同标准版本。
3. 执行复测并保存新 UUID。
4. 按通道级结果判定，不合并新旧插损值。
5. 将最终状态写入完整审计链。
