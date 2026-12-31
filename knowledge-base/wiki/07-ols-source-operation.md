---
doc_id: SIM-INSTR-OLS-SOURCE-001
title: 模拟光源输出稳定性控制
version: "1.0"
category: instrument
manufacturer: SIM
device_model: OLS-200
firmware_version: "*"
error_code: "*"
source_type: simulation
access_scope: demo
effective_from: "2026-01-01T00:00:00Z"
effective_to: null
keywords: [光源, 稳定时间, 输出功率, OLS-200]
---

## 稳定条件

模拟光源 OLS-200 在通电后需要达到配置的预热时间。测试软件应在稳定窗口结束后采集输出功率。记录名义波长、目标输出功率、实际输出功率和漂移。

## 异常识别

若实际输出低于目标值较多，先检查输出连接和内部源状态。若读数缓慢上升或下降，延长稳定时间后重新采集。若仍在漂移，暂停测试并隔离光源。

## 排查步骤

1. 核对光源配置文件中的波长与功率点。
2. 在稳定时间结束前后各记录一次读数。
3. 计算两次读数差，判断是否符合模拟配置。
4. 检查输出端连接器和跳线。
5. 仍异常时停止批量测试，保留光源序号和读数证据。
