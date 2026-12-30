import initialEvent from "../../../contracts/examples/valid/initial.json";

const summaryFields: Array<[string, string]> = [
  ["事件 ID", initialEvent.eventId],
  ["设备", initialEvent.deviceId],
  ["工位", `${initialEvent.factoryId} · ${initialEvent.lineId} · ${initialEvent.stationId}`],
  ["工单", initialEvent.workOrderId],
  ["产品 SN", initialEvent.productSN],
  ["工序", initialEvent.processCode],
  ["测试时间", initialEvent.testTime],
  ["判定", initialEvent.testResult],
  ["本地序号", String(initialEvent.localSequence)],
  ["离线标记", initialEvent.isOffline ? "是" : "否"],
];

export default function App() {
  return (
    <main className="page">
      <header className="masthead">
        <p className="eyebrow">光通信器件制造智能排障助手</p>
        <div className="title-row">
          <h1>光器件测试记录</h1>
          <span className="badge">模拟数据</span>
        </div>
        <p className="phase">
          v0.1 · 本页展示一条固定样例，尚未接入实时设备或诊断服务。
        </p>
      </header>

      <section className="panel" aria-labelledby="event-summary">
        <h2 id="event-summary">事件摘要</h2>
        <dl className="summary">
          {summaryFields.map(([label, value]) => (
            <div className="summary-item" key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="panel" aria-labelledby="channel-details">
        <h2 id="channel-details">8 通道插入损耗</h2>
        <table className="channels">
          <thead>
            <tr>
              <th scope="col">通道</th>
              <th scope="col">样本</th>
              <th scope="col">读数 (dB)</th>
              <th scope="col">0 – 1 dB</th>
            </tr>
          </thead>
          <tbody>
            {initialEvent.channels.map((channel) => (
              <tr key={channel.channel}>
                <td>{channel.channel}</td>
                <td>{channel.sampleNo}</td>
                <td className="value">{channel.value}</td>
                <td aria-hidden="true">
                  <div className="scale">
                    <div style={{ width: `${Number(channel.value) * 100}%` }} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <footer className="page-footer">
        合成数据仅用于本地演示与契约测试，不代表任何真实产线。
      </footer>
    </main>
  );
}
