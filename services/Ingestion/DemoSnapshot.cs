using System.Globalization;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

// Separate, reproducible simulated observations. No precomputed findings or access
// to any customer, factory, evaluation or production database.
internal static class DemoSnapshot
{
    internal const string Order = "CWDM-0808";

    internal static Snapshot Create(bool stale)
    {
        var cutoff = new DateTime(2026, 6, 12, 22, 0, 0, DateTimeKind.Utc);
        var records = new List<TestFact>();
        var queue = new List<QueueFact>();
        var received = new List<Guid>();
        var mes = new List<MesFact>();
        var quality = new List<Guid>();
        var random = new Random(805);
        for (int index = 1; index <= 97; index++)
        {
            Guid? parent = null;
            var passes = index <= 3 ? 2 : 1;
            for (int attempt = 1; attempt <= passes; attempt++)
            {
                var id = Guid.Parse($"0d00e011-f710-4667-a811-{records.Count + 1:D12}");
                var serial = $"SN{index:D3}";
                var values = Enumerable.Range(1, 8).Select(_ =>
                    (0.70 + random.NextDouble() * 0.27).ToString("0.000", CultureInfo.InvariantCulture)).ToArray();
                var failed = attempt < passes;
                if (failed) values[3] = "1.280";
                var fact = new TestFact(id, serial, "OP30", 1, parent, attempt - 1,
                    failed ? "FAIL" : "PASS", cutoff.AddMinutes(-200 + records.Count),
                    "DEMO-01", "R1", values);
                records.Add(fact);
                if (index == 96) queue.Add(new(id, "pending", 0, false));
                else if (index == 97) queue.Add(new(id, "sent", 1, false));
                else
                {
                    queue.Add(new(id, index == 4 ? "sent" : "accepted", 1, index == 4));
                    received.Add(id);
                    quality.Add(id);
                    mes.Add(new(id, serial, fact.ProcessCode, fact.RouteVisit,
                        failed ? "history" : "effective", attempt));
                }
                parent = id;
            }
        }

        return new Snapshot(Order, cutoff, cutoff.AddMinutes(stale ? -60 : -1), true, records.ToArray(),
            received.ToArray(), queue.ToArray(), mes.ToArray(), quality.ToArray(),
            stale ? ["STALE_SNAPSHOT"] : []);
    }
}
