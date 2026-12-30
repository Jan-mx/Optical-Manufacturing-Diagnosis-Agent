using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Omda.Contracts;

namespace Omda.StationCore;

public sealed record Threshold(double Low, double High, string Unit);

public sealed record Reading(double Value, Threshold Threshold)
{
    public bool Pass => Value >= Threshold.Low && Value <= Threshold.High;
}

public sealed record SimulationRule
{
    public const string Version = "R1";
    public const string SpecVersion = "SPEC1";
    public const string FactoryId = "SIM";
    public const string LineId = "L2";
    public const string StationId = "S3";
    public const string ProcessCode = "OP20";
    public const int RouteVisit = 1;

    public static Threshold ChannelThreshold(int channel) => channel % 2 == 0
        ? new Threshold(0.65, 1.00, "dB")
        : new Threshold(0.70, 1.05, "dB");
}

public sealed record SimulationOptions(
    string DeviceId,
    string WorkOrderId,
    string ProductSN,
    Guid? PreviousEventId,
    int BaseVersion,
    int AttemptNo,
    bool Offline,
    int Sequence,
    SimulationMode Mode);

public enum SimulationMode { Normal, HighLoss, NoStandard, MissingChannel }

public sealed record SimulationResult(TestEvent Event, IReadOnlyList<Reading> Readings, string RuleSnapshot);

public static class Simulator
{
    public static SimulationResult Run(SimulationOptions options)
    {
        var values = GenerateValues(options.ProductSN, options.PreviousEventId, options.AttemptNo).ToList();
        if (options.Mode == SimulationMode.MissingChannel) values.RemoveAt(7);
        if (values.Count != 8) throw new InvalidDataException("通道 8 缺失，不能生成完整测试事件。");
        if (options.Mode == SimulationMode.HighLoss) values[3] = 1.250;
        var readings = values.Select((value, index) => new Reading(value, SimulationRule.ChannelThreshold(index + 1)))
            .ToArray();
        var hasStandard = options.Mode != SimulationMode.NoStandard;
        var spec = hasStandard ? SimulationRule.SpecVersion : "UNASSIGNED";
        var result = !hasStandard ? "PENDING" : readings.All(row => row.Pass) ? "PASS" : "FAIL";
        var ruleSnapshot = JsonSerializer.Serialize(new
        {
            ruleVersion = SimulationRule.Version,
            testSpecVersion = spec,
            thresholds = Enumerable.Range(1, hasStandard ? 8 : 0).Select(channel => new
            {
                channel,
                low = SimulationRule.ChannelThreshold(channel).Low.ToString("0.00", CultureInfo.InvariantCulture),
                high = SimulationRule.ChannelThreshold(channel).High.ToString("0.00", CultureInfo.InvariantCulture),
                unit = "dB"
            })
        });
        var channels = readings.Select((reading, index) => new ChannelReading(index + 1, "insertionLoss", 1,
            reading.Value.ToString("0.000", CultureInfo.InvariantCulture), "dB")).ToArray();
        var eventId = Guid.NewGuid();
        var payload = new TestEvent(
            1,
            "test.completed",
            eventId,
            options.DeviceId,
            "boot-01",
            options.Sequence,
            SimulationRule.FactoryId,
            SimulationRule.LineId,
            SimulationRule.StationId,
            options.WorkOrderId,
            SimulationRule.ProcessCode,
            SimulationRule.RouteVisit,
            options.ProductSN,
            options.AttemptNo,
            options.PreviousEventId,
            options.BaseVersion,
            DateTimeOffset.FromUnixTimeMilliseconds(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()).UtcDateTime,
            options.Offline,
            SimulationRule.Version,
            spec,
            result,
            channels.Length,
            $"sim/{options.DeviceId}/{eventId:N}",
            channels);
        return new SimulationResult(payload, readings, ruleSnapshot);
    }

    // Deterministic pseudo-readings: same SN, predecessor, and attempt produce the same values.
    private static IEnumerable<double> GenerateValues(string productSN, Guid? previousEventId, int attemptNo)
    {
        var seedText = $"{productSN}|{previousEventId?.ToString() ?? "initial"}|{attemptNo}";
        var seed = SHA256.HashData(Encoding.UTF8.GetBytes(seedText));
        for (var channel = 0; channel < 8; channel++)
        {
            var fraction = seed[channel] / 256d;
            yield return Math.Round(0.70 + fraction * 0.30, 3);
        }
    }
}
