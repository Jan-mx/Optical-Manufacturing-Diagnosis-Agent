---
doc_id: SIM-SOP-CHANNEL-LOSS-TEST-003
title: 模拟八通道插损测试 SOP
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
keywords: [SOP, 八通道, 插损, 判定]
---

## 测试前准备

确认被测件编号、标准版本、工位配置版本和通道映射版本。执行光源自稳定检查与功率计每日检查。任何检查失败时先处理设备，再开始测试。

## 测试步骤

1. 采集输入基准功率，记录每个通道使用的基准。
2. 将被测件接入模拟夹具，确认通道 1 到 8 对应正确。
3. 依次采集 8 个通道的输出功率。
4. 检查通道号是否完整且唯一。
5. 按现行标准计算插损并生成通道级结果。
6. 任一通道失败或缺失时整件不通过。

## 记录要求

保存原始输入功率、原始输出功率、插损、通道号、时间戳、操作者和判定结果。失败件保留完整数据，不允许只保存通过项。
