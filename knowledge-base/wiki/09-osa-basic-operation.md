---
doc_id: SIM-INSTR-OSA-BASIC-001
title: 模拟光谱仪基础观察方法
version: "1.0"
category: instrument
manufacturer: SIM
device_model: OSA-300
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [光谱仪, 波长, 峰值功率, OSA-300]
---

## 基础用途

模拟光谱仪 OSA-300 用于观察中心波长、峰值功率和明显杂散峰。它不是本项目的插损允收判定设备，但可以作为异常调查中的辅助证据。

## 记录要求

每次观察保存波长范围、分辨率带宽、峰值波长、峰值功率和采集时间。若用于异常分析，应说明与功率计读数之间的关系，不将观察值直接替换标准判定。

## 排查步骤

1. 确认光谱仪参数与测试计划一致。
2. 记录当前峰值位置和峰值功率。
3. 比较同一通道在异常前后的光谱变化。
4. 检查是否存在额外峰或明显噪声。
5. 将光谱截图与原始数据一起归档，标注辅助证据性质。
