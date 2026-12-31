using System.Text.Json.Serialization;

namespace Omda.Contracts;

public sealed record ChannelReading(
    [property: JsonPropertyName("channel")] int Channel,
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("sampleNo")] int SampleNo,
    [property: JsonPropertyName("value")] string Value,
    [property: JsonPropertyName("unit")] string Unit);

public sealed record TestEvent(
    [property: JsonPropertyName("schemaVersion")] int SchemaVersion,
    [property: JsonPropertyName("eventType")] string EventType,
    [property: JsonPropertyName("eventId")] Guid EventId,
    [property: JsonPropertyName("deviceId")] string DeviceId,
    [property: JsonPropertyName("epoch")] string Epoch,
    [property: JsonPropertyName("localSequence")] int LocalSequence,
    [property: JsonPropertyName("factoryId")] string FactoryId,
    [property: JsonPropertyName("lineId")] string LineId,
    [property: JsonPropertyName("stationId")] string StationId,
    [property: JsonPropertyName("workOrderId")] string WorkOrderId,
    [property: JsonPropertyName("processCode")] string ProcessCode,
    [property: JsonPropertyName("routeVisit")] int RouteVisit,
    [property: JsonPropertyName("productSN")] string ProductSN,
    [property: JsonPropertyName("attemptNo")] int AttemptNo,
    [property: JsonPropertyName("previousEventId")] Guid? PreviousEventId,
    [property: JsonPropertyName("baseVersion")] int BaseVersion,
    [property: JsonPropertyName("testTime")] DateTime TestTime,
    [property: JsonPropertyName("isOffline")] bool IsOffline,
    [property: JsonPropertyName("ruleVersion")] string RuleVersion,
    [property: JsonPropertyName("testSpecVersion")] string TestSpecVersion,
    [property: JsonPropertyName("testResult")] string TestResult,
    [property: JsonPropertyName("channelCount")] int ChannelCount,
    [property: JsonPropertyName("measurementRef")] string MeasurementRef,
    [property: JsonPropertyName("channels")] IReadOnlyList<ChannelReading> Channels);

public sealed record UploadReceipt(Guid EventId, DateTime ReceivedAt);
