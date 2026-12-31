# test.completed v1

[JSON Schema](test-event.v1.schema.json) 固定单次模拟测试的传输格式。[OpenAPI](ingestion.openapi.yaml) 约定工位权限、回执、错误码和只读时间线。每次上传通过 X-Attempt-Id 传递新的尝试 UUID。

消息正文保持 v1 事件 JSON 不变。发布者向持久化直连交换机 omda.events 分别按 mes、qms 路由，目标队列为 omda.mes 和 omda.qms。事件 UUID 与目的地共同标识一条 Outbox 任务。每次实际投递有独立审计记录。接收者按事件 UUID 去重，提交业务事务后才确认。各队列有独立死信去向。

## 结构校验

使用 Draft 2020-12，启用格式检查，拒绝未知字段。设备生成小写 UUID v4。测试时间采用 UTC。通道按 1 至 8 顺序各有一条插损读数，单位 dB，用十进制字符串保留原始小数位数。通道多指标和多次采样需要另行演进协议。measurementRef 是不透明的模拟引用，校验无需访问文件或网络。

三个测试套件遍历 [有效样例](examples/valid) 和 [非法样例](examples/invalid)。单条结构合法只说明数据可解析。判定阈值、授权、前序关系和版本冲突都需要额外上下文。

## 状态校验

以下样例使用相同的工厂、工单、SN、工序和工艺访问号。每组从独立快照开始，首条事件在 MES 生效后版本为 1。

| 输入顺序 | 预期 |
| --- | --- |
| initial → initial | 上传重试，沿用 UUID，复用回执和版本 |
| initial → id-collision | 同一 UUID、不同读数，拒绝覆盖，接入契约返回 409 |
| initial → retest | 新 UUID 引用前序。样例首测为 PASS，未经重新授权进入 review。将首测设为 FAIL 时，合法复测推进至版本 2 |
| retest 单独到达 | 缺少前序，暂挂 |
| initial → retest 与 offline-fork | 两台离线设备均基于版本 1。保留两个后继并转复核，禁止按时间或到达顺序自动定案 |

比较重试内容时忽略 JSON 对象属性顺序，保留数组顺序和读数字符串。接入回执只表示已接收。MES 在业务键内串行校验前序和版本，QMS 保存每次测试明细。时间线的 missing 表示查询成功但无记录，unavailable 表示消费者接口不可用。争议冻结后，历史指针只用于审计，不能作为当前有效结果。人工复核操作留待后续版本。
