using System.Text.Json;
using System.Text.RegularExpressions;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

public sealed record RuleChange(string WorkOrderId, string From, string To, DateTime EffectiveAt, decimal Limit);

internal sealed record StationObservation(string Order, TestFact[] Tests, QueueFact[] Queue,
    DateTime ObservedAt, Guid[] PreviousMissing, RuleChange? Change)
{
    internal static async Task<Snapshot> Attach(Snapshot source, string? folder, CancellationToken ct)
    {
        if (folder is null || !Regex.IsMatch(source.WorkOrderId, @"\AWO-EVAL-[A-Z0-9-]{1,55}\z"))
            return source;
        var path = Path.Combine(folder, source.WorkOrderId + ".json");
        if (!File.Exists(path)) return source;
        await using var stream = File.OpenRead(path);
        if (stream.Length > 2_000_000) throw new InvalidDataException();
        var data = await JsonSerializer.DeserializeAsync<StationObservation>(stream,
            new JsonSerializerOptions(JsonSerializerDefaults.Web), ct);
        if (data is null || data.Order != source.WorkOrderId || data.Tests.Length is 0 or > 500 ||
            data.Tests.Any(t => t.Readings.Length != 8) ||
            data.Tests.Select(t => t.EventId).Distinct().Count() != data.Tests.Length)
            throw new InvalidDataException();
        var rejected = data.Tests.Where(t => File.Exists($"/receipts/{t.EventId}.rejected"))
            .Select(t => t.EventId).ToArray();
        return source with { StationAt = data.ObservedAt, StationComplete = true,
            Tests = data.Tests, Queue = data.Queue, MesRejected = rejected,
            PreviousMissing = data.PreviousMissing, Change = data.Change };
    }
}
