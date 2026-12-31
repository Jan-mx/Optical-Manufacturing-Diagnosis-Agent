---
doc_id: SIM-INSTR-OPM-OPERATION-001
title: 模拟光功率计基础操作
version: "1.0"
category: instrument
manufacturer: SIM
device_model: OPM-100
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [光功率计, OPM-100, 通道, 零点, 读数]
---

## 操作前检查

使用模拟 OPM-100 前确认供电、通信接口、通道映射和量程模式。设备标签上的序列号应写入测试记录。若使用 8 通道模式，先执行通道自检，确认 8 个通道编号唯一且状态正常。

## 读数与记录

读数应在稳定时间结束后采集。每次采集记录时间戳、通道号、波长、原始功率值和单位。若同一通道连续读数波动超过模拟配置允许范围，先检查连接，再考虑设备状态。禁止在异常波动未处理时继续批量测试。

## 排查步骤

1. 执行通道自检并保存结果。
2. 用模拟标准源确认输入基准。
3. 逐通道读取功率值，检查是否有通道固定偏高、偏低或无读数。
4. 对无读数通道检查连接器和配置映射。
5. 若自检通过但仍异常，按错误码文档继续调查。
