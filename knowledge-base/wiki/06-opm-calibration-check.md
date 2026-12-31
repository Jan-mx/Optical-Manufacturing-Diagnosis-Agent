---
doc_id: SIM-INSTR-OPM-CALIBRATION-002
title: 模拟光功率计校准核查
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
keywords: [校准核查, 偏置, OPM-100, 模拟基准]
---

## 核查方法

校准核查使用固定输入的模拟基准源。记录名义值、设备读数和差值。核查结果按模拟配置的允差判断。若偏置超差，不能只修改测试软件补偿，应先确认基准源和连接器状态。

## 证据要求

每次核查保留基准源标识、功率点、通道号、环境温度和读数时间。校准核查记录应与测试记录分离，避免把日常读数当作校准证据。

## 排查步骤

1. 确认基准源已预热并达到稳定状态。
2. 分别核查各通道，不使用单通道结果代表整机。
3. 对超差通道重复测量三次，记录均值和极差。
4. 检查连接器端面与线缆状态。
5. 若仍超差，隔离设备并在工单中标记暂停使用。
