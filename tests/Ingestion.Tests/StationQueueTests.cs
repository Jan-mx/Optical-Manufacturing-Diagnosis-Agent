using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Data.Sqlite;
using Omda.StationCore;
using Xunit;

namespace Optical.Manufacturing.Diagnosis.Ingestion.Tests;

public class StationQueueTests
{
    private static readonly Guid InitialEventId = Guid.Parse("531079f2-70b7-4cea-99c3-d40979fd25b9");
    private static readonly Guid RetestEventId = Guid.Parse("05fc9be7-6e7a-4c1b-b578-71eb8a89b8cb");

    private const string ValidEventJson = """
        {
          "schemaVersion": 1,
          "eventType": "test.completed",
          "eventId": "531079f2-70b7-4cea-99c3-d40979fd25b9",
          "deviceId": "SIM-01",
          "epoch": "boot-01",
          "localSequence": 1,
          "factoryId": "SIM",
          "lineId": "L2",
          "stationId": "S3",
          "workOrderId": "WO-101",
          "processCode": "OP20",
          "routeVisit": 1,
          "productSN": "DEMO-101",
          "attemptNo": 1,
          "previousEventId": null,
          "baseVersion": 0,
          "testTime": "2026-02-03T04:05:06Z",
          "isOffline": false,
          "ruleVersion": "R1",
          "testSpecVersion": "SPEC1",
          "testResult": "PASS",
          "channelCount": 8,
          "measurementRef": "sim/101/1",
          "channels": [
            { "channel": 1, "metric": "insertionLoss", "sampleNo": 1, "value": "0.831", "unit": "dB" },
            { "channel": 2, "metric": "insertionLoss", "sampleNo": 1, "value": "0.790", "unit": "dB" },
            { "channel": 3, "metric": "insertionLoss", "sampleNo": 1, "value": "0.945", "unit": "dB" },
            { "channel": 4, "metric": "insertionLoss", "sampleNo": 1, "value": "0.883", "unit": "dB" },
            { "channel": 5, "metric": "insertionLoss", "sampleNo": 1, "value": "0.800", "unit": "dB" },
            { "channel": 6, "metric": "insertionLoss", "sampleNo": 1, "value": "0.911", "unit": "dB" },
            { "channel": 7, "metric": "insertionLoss", "sampleNo": 1, "value": "0.765", "unit": "dB" },
            { "channel": 8, "metric": "insertionLoss", "sampleNo": 1, "value": "0.820", "unit": "dB" }
          ]
        }
        """;

    private static JsonElement ValidPayload(Action<JsonObject>? mutate = null)
    {
        var payload = JsonNode.Parse(ValidEventJson)!.AsObject();
        mutate?.Invoke(payload);
        return JsonSerializer.SerializeToElement(payload);
    }

    private static HttpResponseMessage Json(HttpStatusCode statusCode, string body) => new(statusCode)
    {
        Content = new StringContent(body, Encoding.UTF8, "application/json"),
    };

    private static string Receipt(Guid eventId) => """
        {"eventId":"
        """ + eventId.ToString("D") + """
        ","receivedAt":"2026-02-03T04:05:07Z"}
        """;


    private static int DetailCount(QueueScope scope, Guid eventId)
    {
        using var connection = new SqliteConnection($"Data Source={scope.DatabasePath}");
        connection.Open();
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT COUNT(*) FROM station_channels WHERE event_id = $eventId";
        command.Parameters.AddWithValue("$eventId", eventId.ToString());
        return Convert.ToInt32(command.ExecuteScalar());
    }

    private static List<(string Status, string? Error)> AttemptRows(QueueScope scope)
    {
        using var connection = new SqliteConnection($"Data Source={scope.DatabasePath}");
        connection.Open();
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT status, error FROM station_upload_attempts ORDER BY attempted_at, attempt_id";
        using var reader = command.ExecuteReader();
        var rows = new List<(string Status, string? Error)>();
        while (reader.Read())
        {
            rows.Add((reader.GetString(0), reader.IsDBNull(1) ? null : reader.GetString(1)));
        }

        return rows;
    }

    private static void MarkStateUploading(QueueScope scope)
    {
        using var connection = new SqliteConnection($"Data Source={scope.DatabasePath}");
        connection.Open();
        using var command = connection.CreateCommand();
        command.CommandText = "UPDATE station_queue SET state = 'uploading'";
        command.ExecuteNonQuery();
    }

    private static void ExpireRetry(QueueScope scope)
    {
        using var connection = new SqliteConnection($"Data Source={scope.DatabasePath}");
        connection.Open();
        using var command = connection.CreateCommand();
        command.CommandText = "UPDATE station_queue SET next_retry_at = NULL";
        command.ExecuteNonQuery();
    }

    [Fact]
    public void EnqueueStoresEventSnapshotDetailsAndPendingQueue()
    {
        using var scope = new QueueScope();
        var payload = ValidPayload();
        scope.Queue.Enqueue(payload, "rule snapshot R1");

        var rows = scope.Queue.List();
        var row = Assert.Single(rows);
        Assert.Equal(InitialEventId, row.EventId);
        Assert.Equal("DEMO-101", row.ProductSN);
        Assert.Equal("PASS", row.Result);
        Assert.Equal("pending", row.State);
        Assert.Equal(0, row.Attempts);
        Assert.Null(row.LastError);
        Assert.True(JsonElement.DeepEquals(payload, row.Payload));
        Assert.Equal(8, DetailCount(scope, InitialEventId));
    }

    [Fact]
    public void EnqueueRejectsPayloadWithSevenDetails()
    {
        using var scope = new QueueScope();
        var payload = ValidPayload(payload => payload.Remove("channels", out _));

        Assert.Throws<ArgumentException>(() => scope.Queue.Enqueue(payload, "R1"));
        Assert.Empty(scope.Queue.List());
    }

    [Fact]
    public void EnqueueRejectsDuplicateChannel()
    {
        using var scope = new QueueScope();
        var payload = ValidPayload(payload =>
        {
            var channels = payload["channels"]!.AsArray();
            channels[1] = channels[0]!.DeepClone();
        });

        Assert.Throws<ArgumentException>(() => scope.Queue.Enqueue(payload, "R1"));
        Assert.Empty(scope.Queue.List());
    }

    [Fact]
    public void EnqueueRejectsInvalidSchemaVersion()
    {
        using var scope = new QueueScope();
        var payload = ValidPayload(payload => payload["schemaVersion"] = 2);

        Assert.Throws<ArgumentException>(() => scope.Queue.Enqueue(payload, "R1"));
        Assert.Empty(scope.Queue.List());
    }

    [Fact]
    public void EnqueueIgnoresIdenticalDuplicate()
    {
        using var scope = new QueueScope();
        var payload = ValidPayload();
        scope.Queue.Enqueue(payload, "R1");
        scope.Queue.Enqueue(payload, "R1");

        var row = Assert.Single(scope.Queue.List());
        Assert.Equal(0, row.Attempts);
    }

    [Fact]
    public void EnqueueRejectsSameEventIdWithDifferentContent()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var conflicting = ValidPayload(payload => payload["measurementRef"] = "sim/101/1-conflict");

        Assert.Throws<InvalidOperationException>(() => scope.Queue.Enqueue(conflicting, "R1"));
        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("pending", row.State);
    }

    [Fact]
    public void RetestMustUseNewEventId()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var sameIdRetest = ValidPayload(payload =>
        {
            payload["eventId"] = InitialEventId.ToString();
            payload["previousEventId"] = InitialEventId.ToString();
            payload["baseVersion"] = 1;
            payload["attemptNo"] = 2;
        });

        Assert.Throws<InvalidOperationException>(() => scope.Queue.Enqueue(sameIdRetest, "R1"));

        var acceptedRetest = ValidPayload(payload =>
        {
            payload["eventId"] = RetestEventId.ToString();
            payload["previousEventId"] = InitialEventId.ToString();
            payload["baseVersion"] = 1;
            payload["attemptNo"] = 2;
        });
        scope.Queue.Enqueue(acceptedRetest, "R1");

        Assert.Equal([InitialEventId, RetestEventId], scope.Queue.List().Select(row => row.EventId));
    }

    [Fact]
    public async Task UploadSendsBearerTokenAttemptIdAndValidatesReceipt()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.Accepted, Receipt(InitialEventId)));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        var uploaded = await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        Assert.True(uploaded);
        var request = Assert.Single(handler.Captured);
        Assert.Equal("Bearer", request.Scheme);
        Assert.Equal("station-token", request.Credential);
        Assert.NotNull(request.AttemptId);
        Assert.Equal(new Uri("http://127.0.0.1:5180/api/v1/test-events"), request.RequestUri);
        Assert.Contains("\"eventId\":\"531079f2-70b7-4cea-99c3-d40979fd25b9\"", request.Content);

        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("accepted", row.State);
        Assert.Equal(1, row.Attempts);
        Assert.Null(row.LastError);
        Assert.Equal([("success", null)], AttemptRows(scope).Select(row => (row.Status, row.Error)));
    }

    [Fact]
    public async Task RetryUsesSameEventIdAndNewAttemptIdAfterLostReceipt()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.Accepted, "{}"));
        handler.Responses.Enqueue(Json(HttpStatusCode.Accepted, Receipt(InitialEventId)));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        ExpireRetry(scope);
        await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);
        var afterInvalidReceipt = Assert.Single(scope.Queue.List());
        Assert.Equal("pending", afterInvalidReceipt.State);
        Assert.Equal(1, afterInvalidReceipt.Attempts);

        ExpireRetry(scope);
        await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("accepted", row.State);
        Assert.Equal(2, handler.Captured.Count);
        Assert.All(handler.Captured, request => Assert.Contains(
            InitialEventId.ToString(), request.Content, StringComparison.Ordinal));
        Assert.NotEqual(handler.Captured[0].AttemptId, handler.Captured[1].AttemptId);
    }

    [Fact]
    public async Task TemporaryFailureStoresErrorAndSchedulesBackoff()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.ServiceUnavailable, """{"error":"unavailable"}"""));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        var uploaded = await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        Assert.True(uploaded);
        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("pending", row.State);
        Assert.Equal(1, row.Attempts);
        Assert.Contains("503", row.LastError, StringComparison.Ordinal);
        Assert.Contains("unavailable", row.LastError, StringComparison.Ordinal);
        Assert.Equal([("temp-failed", row.LastError)], AttemptRows(scope).Select(row => (row.Status, row.Error)));
    }

    [Fact]
    public async Task UploadStopsAfterTemporaryAttemptLimit()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        for (var attempt = 0; attempt < StationQueue.MaxUploadAttempts; attempt++)
        {
            handler.Responses.Enqueue(Json(HttpStatusCode.InternalServerError, """{"error":"failed"}"""));
        }

        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };
        for (var attempt = 0; attempt < StationQueue.MaxUploadAttempts; attempt++)
        {
            ExpireRetry(scope);
            Assert.True(await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None));
            Assert.Equal(attempt + 1, Assert.Single(scope.Queue.List()).Attempts);
        }

        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("blocked", row.State);
        Assert.Equal(StationQueue.MaxUploadAttempts, row.Attempts);
        Assert.False(await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None));
        Assert.Equal(StationQueue.MaxUploadAttempts, handler.Captured.Count);
    }

    [Fact]
    public async Task PermanentErrorBlocksManualRetry()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.BadRequest, """{"error":"schema"}"""));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);
        var blocked = Assert.Single(scope.Queue.List());
        Assert.Equal("blocked", blocked.State);
        Assert.Contains("400", blocked.LastError, StringComparison.Ordinal);

        scope.Queue.Retry(blocked.EventId);
        var pending = Assert.Single(scope.Queue.List());
        Assert.Equal("pending", pending.State);
        Assert.Equal(0, pending.Attempts);
        Assert.Null(pending.LastError);
    }

    [Fact]
    public async Task ManualRetryCannotResurrectAcceptedEvent()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.Accepted, Receipt(InitialEventId)));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };
        await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        Assert.Throws<InvalidOperationException>(() => scope.Queue.Retry(InitialEventId));
        Assert.Equal("accepted", Assert.Single(scope.Queue.List()).State);
    }

    [Fact]
    public async Task StoredErrorsDoNotLeakBearerToken()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new StubHandler();
        handler.Responses.Enqueue(Json(HttpStatusCode.Forbidden, """{"error":"token station-token rejected"}"""));
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        var row = Assert.Single(scope.Queue.List());
        Assert.DoesNotContain("station-token", row.LastError, StringComparison.Ordinal);
        Assert.All(AttemptRows(scope), attempt => Assert.DoesNotContain("station-token", attempt.Error, StringComparison.Ordinal));
    }

    [Fact]
    public async Task TimeoutIsStoredAsTemporaryFailure()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        var handler = new ThrowingHandler(new TaskCanceledException());
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:5180/") };

        var uploaded = await scope.Queue.UploadNextAsync(client, "station-token", CancellationToken.None);

        Assert.True(uploaded);
        var row = Assert.Single(scope.Queue.List());
        Assert.Equal("pending", row.State);
        Assert.Equal(1, row.Attempts);
        Assert.Contains("timed out", row.LastError, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void RestartRecoversInterruptedUpload()
    {
        using var scope = new QueueScope();
        scope.Queue.Enqueue(ValidPayload(), "R1");
        MarkStateUploading(scope);

        var restarted = new StationQueue(scope.DatabasePath);
        var row = Assert.Single(restarted.List());
        Assert.Equal("pending", row.State);
    }

    private sealed class QueueScope : IDisposable
    {
        private readonly string root = Path.Combine(
            Path.GetTempPath(), "omda-station-core-tests", Guid.NewGuid().ToString("N"));

        public QueueScope()
        {
            Directory.CreateDirectory(root);
            DatabasePath = Path.Combine(root, "station.db");
            Queue = new StationQueue(DatabasePath);
        }

        public StationQueue Queue { get; }

        public string DatabasePath { get; }

        public void Dispose()
        {
            try
            {
                Directory.Delete(root, recursive: true);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
            }
        }
    }

    private sealed record CapturedRequest(
        string? Scheme,
        string? Credential,
        string? AttemptId,
        Uri? RequestUri,
        string Content);

    private sealed class StubHandler : HttpMessageHandler
    {
        public List<CapturedRequest> Captured { get; } = [];

        public Queue<HttpResponseMessage> Responses { get; } = new();

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken)
        {
            var authorization = request.Headers.Authorization;
            request.Headers.TryGetValues("X-Attempt-Id", out var attemptIds);
            var content = request.Content is null
                ? string.Empty
                : await request.Content.ReadAsStringAsync(cancellationToken);
            Captured.Add(new CapturedRequest(
                authorization?.Scheme,
                authorization?.Parameter,
                attemptIds?.SingleOrDefault(),
                request.RequestUri,
                content));
            Assert.True(Responses.Count > 0, "Test handler has no response prepared.");
            return Responses.Dequeue();
        }
    }

    private sealed class ThrowingHandler(Exception exception) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken) => Task.FromException<HttpResponseMessage>(exception);
    }
}
