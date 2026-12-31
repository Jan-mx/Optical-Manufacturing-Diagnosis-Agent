---
doc_id: SIM-INSTR-SWITCH-MAPPING-001
title: 模拟光开关通道映射校验
version: "1.0"
category: instrument
manufacturer: SIM
device_model: OSW-800
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [光开关, 通道映射, 重复通道, 自检]
---

## 映射规则

模拟光开关 OSW-800 的每个测试工位配置必须有唯一的输入通道到输出端口映射。声明 8 个通道时，编号应为 1 到 8，且不允许重复。通道映射变更必须经过版本控制，避免测试软件与物理端口不一致。

## 证据要求

每次测试前保存映射清单、自检结果和返回的光功率。若自检能到达端口但功率异常，应区分开关故障、线缆故障和被测件故障。

## 排查步骤

1. 导出当前映射清单并与工位配置版本比对。
2. 执行全端口自检，记录每个端口的响应。
3. 检查是否有端口没有响应或响应异常。
4. 用已知模拟跳线交叉验证异常端口。
5. 若映射错误，停止测试并重新下发正确版本。
