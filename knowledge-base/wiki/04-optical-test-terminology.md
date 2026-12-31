---
doc_id: SIM-FOUND-TERMINOLOGY-004
title: 模拟光测试术语与单位约定
version: "1.0"
category: optical_fundamental
manufacturer: "*"
device_model: "*"
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [术语, dBm, dB, 通道, 判定口径]
---

## 常用术语

dBm 表示绝对光功率参考值，dB 表示相对差值。模拟产线中输入基准、输出读数使用 dBm，插损和允收上下限使用 dB。通道号是物理或逻辑通道的唯一序号，重复号或跳号都会破坏判定口径。

## 判定口径

允收区间通常写作 [0.70, 1.05] dB，包含边界值。若记录的插损为 0.705 dB，必须先确认仪器有效位数和标准精度要求，再判定是否通过。禁止把“约等于”边界直接写成通过，除非标准明确允许舍入方法。

## 排查步骤

1. 确认报告中的单位、小数位和边界含义。
2. 检查通道号是否连续且唯一。
3. 对照标准版本号，避免混用历史阈值。
4. 对边界值保留原始读数和计算过程。
5. 若术语含义冲突，以现行标准文档为准并记录解释。
