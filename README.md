# Optical Manufacturing Diagnosis Agent

**光通信器件制造智能排障助手** · 面向 CWDM / DWDM 波分复用器测试，追踪一条测试记录从仪器采集、上位机落盘、消息投递到 MES 过站和 QMS 质检的全过程。

> **v0.2 模拟生产链路**　Windows 工位在 SQLite 保存八通道事件，恢复联网后向接入服务补传。后台通过 PostgreSQL Outbox 和 RabbitMQ 分发给 MES、QMS，支持按 UUID 追踪。React 仍显示静态样例，FastAPI 仅提供健康检查。AI 诊断尚未实现。

## 本地运行

在项目根目录使用 PowerShell 7.4 或更高版本。容器演示需要本机 Docker Linux 引擎和 Compose。第一次构建需要联网下载镜像与依赖，无需模型密钥。

```powershell
./scripts/preflight.ps1
./scripts/start.ps1
./scripts/verify.ps1
```

打开 [八通道模拟记录](http://127.0.0.1:5182/)。页面使用固定的[首测样例](contracts/examples/valid/initial.json)。[接入服务](http://127.0.0.1:5180/health)和[诊断服务](http://127.0.0.1:5181/health)均提供健康检查。三个端口只绑定本机。

预检首次生成本地 `.env`，从 v0.1 升级时自动补充本地凭据。请与演示卷一起保留，避免提交。启动脚本配置 PostgreSQL、pgvector、Redis、RabbitMQ 和各业务库。验证脚本检查九个容器和访问权限，在演示表插入一条临时记录，连续执行两次迁移并核对数据，最后移除该记录。

```powershell
./scripts/stop.ps1
```

停止脚本只移除本项目的容器和网络，保留数据库与消息卷。再次运行 `./scripts/start.ps1` 可恢复演示。

## 构建与契约测试

在 Windows 上验证的工具版本为 .NET SDK 10.0.405、Python 3.11、uv 0.12.7、Node.js 22.23.1 和 npm 11.7.0。

```powershell
./scripts/preflight.ps1 -BuildTools
./scripts/test.ps1
```

`test.ps1` 可独立运行，无需 Docker。脚本构建 .NET 项目，执行 xUnit、WPF 冒烟验证、pytest 和 Vitest，再构建 React 页面。三套测试读取同一份[事件契约及正反例](contracts/README.md)。

## 从断网测试到事件追踪

先启动容器，然后在 Windows 项目根目录运行以下命令。启动脚本仅向当前工位进程传递对应设备的上传凭据。

```powershell
./scripts/station.ps1 -Device SIM-01 -Offline
```

1. 使用新工单与 SN，选择「通道 4 超限」并开始测试。关闭窗口，以相同命令重启，检查本地历史和待上传队列。模拟数据保存在用户本地应用数据目录下的 `OMDA/Station/<设备号>/station.db`。
2. 恢复联网并等待接入确认。选中首测记录，改用「正常读数」并复测。复测产生新 UUID，上传重试保留原 UUID。
3. 执行 `./scripts/timeline.ps1 -EventId <事件UUID>` 查看接入、发布、MES 和 QMS 记录。首次失败后复测合格，MES 生效版本应为 2，QMS 对每个事件各保存 8 条明细。
4. 可另开 SIM-02，使用同一工单、SN、首测 UUID 和基础版本 1 生成竞争后继。两条后继均进入争议状态，需要复核。工位按选中前序估算下一基础版本，最终版本由 MES 核定。

## 容器集成验证

在独立的本机模拟环境中按需执行。测试使用随机工单，保留模拟事件作为核查证据。

```powershell
./scripts/test-flow.ps1
./scripts/test-recovery.ps1
./scripts/test-dead-letter.ps1
```

- `test-flow.ps1` 验证并发重试、越权、载荷冲突、复测、乱序补传和跨设备争议。
- `test-recovery.ps1` 会依次暂停和恢复两个消费者，重放测试消息，核对恢复后的业务结果。
- `test-dead-letter.ps1` 使用迁移账号注入一条故意不完整的合成消息，验证两条死信队列各增加一条记录。不会通过业务 API 暴露故障注入能力。

## 后续诊断目标

> 上位机有 100 条测试记录，为什么 MES 只有 95 条？

排查的第一步是确认两边在数什么。以同一工单、工序、班次和截止时间内的 **8 通道 CWDM 模拟测试** 为例，每次测试生成一个事件，通道读数属于该事件的明细。MES 展示每件产品在该工序的当前有效结果。

| 核对步骤 | 示例证据 | 可以得出的结论 |
| --- | --- | --- |
| 统计测试事件 | 100 个事件 ID，对应 97 个产品序列号（SN） | 其中 3 次为额外复测 |
| 核对有效结果 | 97 个预期结果中，95 个与 MES 当前版本一致 | 还需解释 2 个产品的差异 |
| 检查上传队列 | 其中 1 个事件仍在本地队列，尚未发送 | 1 个待上传 |
| 追踪最后一个事件 | 能找到发送日志，缺少接收和入库证据 | 1 个待核实，需查服务端消费记录 |

**超时也可能对应成功入库。** 如果上位机记录了请求超时，但 MES 已保存同一事件 ID 和版本，报告应标记「已入库，回执异常」。该事件计入已匹配记录，避免重复补传。

## 规划中的诊断工作台

三栏工作台将任务列表、排障对话和证据明细放在同一界面。工程师可以按 SN、设备或工单发起调查，展开工具结果，并沿事件时间线核实每条结论。

| 现场问题 | 首选证据 | 诊断输出 |
| --- | --- | --- |
| 更换设备复测后，MES 仍显示旧结果 | 两台设备的事件、前序版本、规则执行记录 | 区分补传迟到、并发冲突和非法状态转换 |
| 上位机与 QMS 的合格判定不同 | 原始通道读数、工单绑定标准、生效时间 | 列出判定所用版本及受影响的事件 |
| 仪器反复报告同一错误码 | 仪器型号、固件、通信记录、适用手册章节 | 引用对应段落，指出仍需采集的证据 |

## 设计架构

```mermaid
flowchart LR
    subgraph Win["Windows · 模拟测试工位"]
        Meter["模拟光学仪器"] --> Host["WPF 上位机"]
        Host --> Local[("SQLite")]
        Local --> Worker["上传服务"]
    end
    subgraph Backend["Docker Compose · 业务与诊断服务"]
        API["ASP.NET Core 数据接入"] --> MQ["RabbitMQ"]
        MQ --> MES["MES 过站"]
        MQ --> QMS["QMS 质检"]
        MES --> DB[("PostgreSQL")]
        QMS --> DB
        Web["React 工作台"] --> Agent["FastAPI / LangGraph"]
        Agent --> Tools["只读 MCP 工具"]
        Tools -.-> API
        Tools -.-> MES
        Tools -.-> QMS
        Tools --> RAG["章节树与混合检索"]
        RAG --> KB[("PostgreSQL / pgvector")]
    end
    Worker --> API
    Host -.->|工位快照| API
    Agent --> Model["云端模型 API"]
```

- **事件核对**　确定性程序负责去重、版本比较和状态校验。Agent 选择调查步骤，归纳已确认事实、候选原因和下一步核查建议。
- **离线工位**　报告标明快照时间。若工位已断网且没有新快照，当前队列状态标为未知。
- **知识检索**　计划复用 [MarkHarness](https://github.com/Jan-mx/MarkHarness) 的 Markdown 章节树与混合检索能力，扩展设备型号、固件版本、错误码及文档时效过滤。
- **诊断评测**　通过可回放的故障场景检验工具选择、证据引用和根因判断。评测答案与 Agent 可读取的数据分开保存。

## 开发路线

| 里程碑 | 可验证的交付目标 |
| --- | --- |
| v0.1 | 初始化工程、接口契约、数据库迁移和容器健康检查 |
| v0.2 | 在 Windows 模拟测试，演示离线落盘、补传与 MES / QMS 消费 |
| v0.3 | 在工作台重现 100 与 95 的差异，逐条打开诊断证据 |
| v0.4 | 通过工具检索仪器手册，并跳转至对应版本的原文章节 |
| v0.5 | 回放故障、核对预期结果并生成评测报告 |
| v1.0 | 提供可复现的部署与演示流程、回归测试及验收记录 |

## 运行边界

首期只使用模拟仪器和合成生产数据。诊断工具只读，故障注入由独立的模拟控制端执行。项目不连接真实产线，也不控制生产设备。

对话、向量生成与重排计划采用云端 API。本版可离线测试和联网补传，所有判断以合成数据和演示规则为限。
