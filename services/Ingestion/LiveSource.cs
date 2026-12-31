using System.Globalization;
using System.Net;
using System.Text.Json;
using Npgsql;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

// Read-only evidence source for the diagnosis service. Orders and snapshot
// facts come from intake; MES and QMS are queried independently so one
// unavailable source cannot hide another.
public static class LiveSource
{
    private const string FactoryId = "SIM";
    private const string LineId = "L2";
    private const string StationId = "S3";
    private const int MaxEvents = 500;
    private const int MaxReadingsPerEvent = 8;

    internal sealed record ReaderResult<T>(T Value, string[] Warnings, bool NotFound = false);

    private sealed record DeliveryDocument(
        Guid EventId,
        string? Status,
        long? ServerVersion,
        DateTime? ReceivedAt,
        string ProductSN = "",
        string ProcessCode = "",
        int RouteVisit = 0,
        string[]? Channels = null);

    public static async Task<string[]> Orders(NpgsqlDataSource db, CancellationToken ct)
    {
        await using var command = db.CreateCommand("""
            SELECT DISTINCT payload->>'workOrderId'
            FROM intake.events
            WHERE payload->>'factoryId'=$1 AND payload->>'lineId'=$2
                AND payload->>'stationId'=$3 AND payload->>'workOrderId' IS NOT NULL
            ORDER BY 1
            """);
        command.Parameters.AddWithValue(FactoryId);
        command.Parameters.AddWithValue(LineId);
        command.Parameters.AddWithValue(StationId);

        await using var reader = await command.ExecuteReaderAsync(ct);
        var orders = new List<string>();
        while (await reader.ReadAsync(ct))
        {
            orders.Add(reader.GetString(0));
        }

        return [.. orders];
    }

    public static async Task<Snapshot> Read(string order, DateTime asOf, NpgsqlDataSource db,
        IHttpClientFactory http, IConfiguration config, CancellationToken ct)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(order);
        var cutoff = DateTime.SpecifyKind(asOf, DateTimeKind.Utc);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(8));
        var scope = timeout.Token;

        var tests = ReadTestsAsync(order, cutoff, db, scope);
        var mes = ReadMesAsync(order, cutoff, http, config, ct, scope);
        var qms = ReadQmsAsync(order, cutoff, http, config, ct, scope);
        try
        {
            await Task.WhenAll(tests, mes, qms);
        }
        catch (Exception e) when (!ct.IsCancellationRequested &&
            e is OperationCanceledException or NpgsqlException or HttpIOException)
        {
            if (scope.IsCancellationRequested)
                throw new TimeoutException("EVIDENCE_SOURCE_TIMEOUT", e);
            throw;
        }

        if (tests.Result.Value.Length == 0)
            throw new KeyNotFoundException("UNKNOWN_WORK_ORDER");

        var snapshot = new Snapshot(
            order,
            cutoff,
            StationAt: null,
            StationComplete: false,
            tests.Result.Value,
            Received: tests.Result.Value.Select(t => t.EventId).ToArray(),
            Queue: [],
            Mes: mes.Result.Warnings.Length == 0 ? mes.Result.Value : null,
            Quality: qms.Result.Warnings.Length == 0 ? qms.Result.Value : null,
            Warnings: [.. tests.Result.Warnings,
                .. mes.Result.Warnings, .. qms.Result.Warnings]);
        return await StationObservation.Attach(snapshot, config["SIM_SNAPSHOT_DIR"], ct);
    }

    private static async Task<ReaderResult<TestFact[]>> ReadTestsAsync(
        string order, DateTime cutoff, NpgsqlDataSource db, CancellationToken ct)
    {
        await using var command = db.CreateCommand("""
            SELECT e.event_id, e.payload->>'productSN', e.payload->>'processCode',
                   (e.payload->>'routeVisit')::numeric::int,
                   (e.payload->>'previousEventId')::uuid,
                   (e.payload->>'baseVersion')::numeric::bigint,
                   e.payload->>'testResult', e.payload->>'testTime', e.payload->>'deviceId',
                   e.payload->>'ruleVersion', c.item->>'value', (e.payload->>'attemptNo')::int
            FROM intake.events e
            CROSS JOIN jsonb_array_elements(e.payload->'channels')
                WITH ORDINALITY AS c(item, ordinal)
            WHERE e.payload->>'factoryId'=$1 AND e.payload->>'lineId'=$2
                AND e.payload->>'stationId'=$3 AND e.payload->>'workOrderId'=$4
                AND e.payload->>'testTime' IS NOT NULL
                AND (e.payload->>'testTime')::timestamptz <= $5
                AND e.received_at <= $5
            ORDER BY e.payload->>'testTime', e.event_id, c.ordinal
            """);
        command.Parameters.AddWithValue(FactoryId);
        command.Parameters.AddWithValue(LineId);
        command.Parameters.AddWithValue(StationId);
        command.Parameters.AddWithValue(order);
        command.Parameters.AddWithValue(cutoff);

        var events = new List<TestEventBuilder>();
        await using var reader = await command.ExecuteReaderAsync(ct);
        while (await reader.ReadAsync(ct))
        {
            var id = reader.GetGuid(0);
            if (events.Count == 0 || events[^1].EventId != id)
            {
                if (events.Count == MaxEvents) throw new InvalidDataException("TOO_MANY_EVENTS");
                events.Add(new(
                    id, reader.GetString(1), reader.GetString(2), reader.GetInt32(3),
                    reader.IsDBNull(4) ? null : reader.GetGuid(4), reader.GetInt64(5),
                    reader.GetString(6), ParseUtc(reader.GetString(7)), reader.GetString(8),
                    reader.GetString(9),reader.GetInt32(11)));
            }

            events[^1].AddReading(reader.GetString(10));
        }

        return new([.. events.Select(row => row.Build())], []);
    }

    internal static async Task<ReaderResult<MesFact[]>> ReadMesAsync(
        string order, DateTime cutoff, IHttpClientFactory http, IConfiguration config,
        CancellationToken caller, CancellationToken ct)
    {
        var result = await ReadDeliveryAsync(order, cutoff, "mes", http, config, caller, ct);
        return new([.. result.Value.Select(row => new MesFact(
            row.EventId,
            row.ProductSN,
            row.ProcessCode,
            row.RouteVisit,
            row.Status ?? throw new InvalidDataException("MES_STATUS_MISSING"),
            row.ServerVersion))], result.Warnings, result.NotFound);
    }

    private static async Task<ReaderResult<Guid[]>> ReadQmsAsync(
        string order, DateTime cutoff, IHttpClientFactory http, IConfiguration config,
        CancellationToken caller, CancellationToken ct)
    {
        var result = await ReadDeliveryAsync(order, cutoff, "qms", http, config, caller, ct);
        return new([.. result.Value.Select(row => row.EventId)], result.Warnings, result.NotFound);
    }

    private static async Task<ReaderResult<List<DeliveryDocument>>> ReadDeliveryAsync(
        string order, DateTime cutoff, string destination, IHttpClientFactory http,
        IConfiguration config, CancellationToken caller, CancellationToken ct)
    {
        var token = config["TRACE_TOKEN"];
        if (string.IsNullOrWhiteSpace(token))
        {
            return new([], [$"DELIVERY_{destination.ToUpperInvariant()}_TOKEN_MISSING"]);
        }

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(2));
        using var client = http.CreateClient("trace");
        client.DefaultRequestHeaders.Authorization = new("Bearer", token);
        var uri = $"http://{destination}:8080/internal/work-orders/" +
            $"{Uri.EscapeDataString(order)}?asOf={Uri.EscapeDataString(cutoff.ToString("O"))}";
        try
        {
            using var response = await client.GetAsync(uri, timeout.Token);
            if (response.StatusCode == HttpStatusCode.NotFound)
                return new([], [], true);
            response.EnsureSuccessStatusCode();
            var envelope = await response.Content.ReadFromJsonAsync<DeliveryEnvelope>(timeout.Token);
            if (envelope?.Events is not { } documents || envelope.WorkOrderId != order ||
                envelope.AsOf != cutoff || envelope.Role != destination || documents.Count > MaxEvents)
                throw new JsonException("Invalid scope");
            return new(documents, []);
        }
        catch (HttpRequestException e)
        {
            var code = e.StatusCode == HttpStatusCode.NotFound ? "NOT_FOUND" : "UNAVAILABLE";
            return new([], [$"DELIVERY_{destination.ToUpperInvariant()}_{code}"]);
        }
        catch (JsonException)
        {
            return new([], [$"DELIVERY_{destination.ToUpperInvariant()}_INVALID"]);
        }
        catch (TaskCanceledException) when (!caller.IsCancellationRequested)
        {
            return new([], [$"DELIVERY_{destination.ToUpperInvariant()}_TIMEOUT"]);
        }
        catch (HttpIOException)
        {
            return new([], [$"DELIVERY_{destination.ToUpperInvariant()}_UNAVAILABLE"]);
        }
    }

    private sealed record DeliveryEnvelope(string WorkOrderId, DateTime AsOf, string Role, List<DeliveryDocument> Events);

    private static DateTime ParseUtc(string value) => DateTimeOffset.TryParse(
        value, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal |
        DateTimeStyles.AssumeUniversal, out var parsed)
        ? parsed.UtcDateTime
        : throw new InvalidDataException("INVALID_EVENT_TIME");

    private sealed class TestEventBuilder(
        Guid eventId, string productSN, string processCode, int routeVisit,
        Guid? previousEventId, long baseVersion, string testResult, DateTime testTime,
        string deviceId, string ruleVersion, int attemptNo)
    {
        private readonly List<string> readings = [];

        public Guid EventId { get; } = eventId;

        public void AddReading(string reading)
        {
            if (readings.Count >= MaxReadingsPerEvent)
                throw new InvalidDataException("TEST_DETAIL_OVERFLOW");
            readings.Add(reading);
        }

        public TestFact Build() => readings.Count == MaxReadingsPerEvent
            ? new(EventId, productSN, processCode, routeVisit, previousEventId, baseVersion,
                testResult, testTime, deviceId, ruleVersion, [.. readings], attemptNo)
            : throw new InvalidDataException("TEST_DETAIL_INCOMPLETE");
    }
}
