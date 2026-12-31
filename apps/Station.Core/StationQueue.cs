using System.Globalization;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Omda.Contracts;

namespace Omda.StationCore;

/// <summary>
/// Durable local upload queue for station test events. Event content, channel
/// details, the rule snapshot and the queue entry are committed in one SQLite
/// transaction; the server deduplicates by event ID, so uploads interrupted by
/// a crash or a lost receipt are safe to repeat.
/// </summary>
public sealed class StationQueue
{
    public const int MaxUploadAttempts = 5;

    private const string SchemaSql = """
        CREATE TABLE IF NOT EXISTS station_events (
            event_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            rule_snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS station_channels (
            event_id TEXT NOT NULL REFERENCES station_events(event_id),
            channel INTEGER NOT NULL,
            metric TEXT NOT NULL,
            sample_no INTEGER NOT NULL,
            value TEXT NOT NULL,
            unit TEXT NOT NULL,
            PRIMARY KEY (event_id, channel)
        );

        CREATE TABLE IF NOT EXISTS station_queue (
            queue_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE REFERENCES station_events(event_id),
            state TEXT NOT NULL CHECK (state IN ('pending', 'uploading', 'accepted', 'blocked')),
            attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            last_error TEXT,
            next_retry_at TEXT,
            enqueued_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS station_upload_attempts (
            attempt_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL REFERENCES station_events(event_id),
            status TEXT NOT NULL CHECK (status IN ('sent', 'success', 'temp-failed', 'blocked', 'cancelled', 'failed')),
            http_status INTEGER,
            error TEXT,
            attempted_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS station_receipts (
            event_id TEXT PRIMARY KEY REFERENCES station_events(event_id),
            attempt_id TEXT NOT NULL REFERENCES station_upload_attempts(attempt_id),
            received_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS station_logs (
            log_id TEXT PRIMARY KEY,
            at TEXT NOT NULL,
            level TEXT NOT NULL,
            device_id TEXT NOT NULL,
            message TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS station_events_sn
            ON station_events(json_extract(payload, '$.productSN'));
        CREATE INDEX IF NOT EXISTS station_events_order
            ON station_events(json_extract(payload, '$.workOrderId'));
        """;

    private readonly string databasePath;

    public StationQueue(string databasePath)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(databasePath);
        this.databasePath = Path.GetFullPath(databasePath);
        var directory = Path.GetDirectoryName(this.databasePath);
        if (!string.IsNullOrEmpty(directory))
        {
            Directory.CreateDirectory(directory);
        }

        Initialize();
        // Rows left in 'uploading' by a crash are safe to reset because the
        // server deduplicates repeated event IDs.
        ResetInterruptedUploads();
    }

    public void Enqueue(JsonElement payload, string ruleSnapshot)
    {
        if (payload.ValueKind != JsonValueKind.Object)
        {
            throw new ArgumentException("Payload must be a JSON object.", nameof(payload));
        }

        payload = payload.Clone();
        if (!EventSchema.Matches(payload))
        {
            throw new ArgumentException("Payload does not match the production test-event v1 schema.", nameof(payload));
        }

        var eventId = Guid.Parse(GetRequiredString(payload, "eventId"));
        var payloadJson = JsonSerializer.Serialize(payload);
        var enqueuedAt = Timestamp(DateTime.UtcNow);

        using var connection = OpenConnection();
        using var transaction = connection.BeginTransaction();

        bool? duplicateState = null;
        using (var select = connection.CreateCommand())
        {
            select.Transaction = transaction;
            select.CommandText = "SELECT payload, rule_snapshot FROM station_events WHERE event_id = $eventId";
            select.Parameters.AddWithValue("$eventId", eventId.ToString());
            using var reader = select.ExecuteReader();
            if (reader.Read())
            {
                using var stored = JsonDocument.Parse(reader.GetString(0));
                duplicateState = JsonElement.DeepEquals(stored.RootElement, payload) && reader.GetString(1) == ruleSnapshot;
            }
        }

        if (duplicateState is not null)
        {
            transaction.Commit();
            if (duplicateState.Value)
            {
                return;
            }

            throw new InvalidOperationException($"Event {eventId} is already queued with different content.");
        }

        using (var insertEvent = connection.CreateCommand())
        {
            insertEvent.Transaction = transaction;
            insertEvent.CommandText = """
                INSERT INTO station_events (event_id, payload, rule_snapshot, created_at)
                VALUES ($eventId, $payload, $ruleSnapshot, $createdAt)
                """;
            insertEvent.Parameters.AddWithValue("$eventId", eventId.ToString());
            insertEvent.Parameters.AddWithValue("$payload", payloadJson);
            insertEvent.Parameters.AddWithValue("$ruleSnapshot", ruleSnapshot);
            insertEvent.Parameters.AddWithValue("$createdAt", enqueuedAt);
            insertEvent.ExecuteNonQuery();
        }

        using (var insertChannel = connection.CreateCommand())
        {
            insertChannel.Transaction = transaction;
            insertChannel.CommandText = """
                INSERT INTO station_channels (event_id, channel, metric, sample_no, value, unit)
                VALUES ($eventId, $channel, $metric, $sampleNo, $value, $unit)
                """;
            foreach (var channel in payload.GetProperty("channels").EnumerateArray())
            {
                insertChannel.Parameters.Clear();
                insertChannel.Parameters.AddWithValue("$eventId", eventId.ToString());
                insertChannel.Parameters.AddWithValue("$channel", channel.GetProperty("channel").GetInt32());
                insertChannel.Parameters.AddWithValue("$metric", channel.GetProperty("metric").GetString());
                insertChannel.Parameters.AddWithValue("$sampleNo", channel.GetProperty("sampleNo").GetInt32());
                insertChannel.Parameters.AddWithValue("$value", channel.GetProperty("value").GetString());
                insertChannel.Parameters.AddWithValue("$unit", channel.GetProperty("unit").GetString());
                insertChannel.ExecuteNonQuery();
            }
        }

        using (var insertQueue = connection.CreateCommand())
        {
            insertQueue.Transaction = transaction;
            insertQueue.CommandText = """
                INSERT INTO station_queue (event_id, state, attempts, enqueued_at)
                VALUES ($eventId, 'pending', 0, $enqueuedAt)
                """;
            insertQueue.Parameters.AddWithValue("$eventId", eventId.ToString());
            insertQueue.Parameters.AddWithValue("$enqueuedAt", enqueuedAt);
            insertQueue.ExecuteNonQuery();
        }

        transaction.Commit();
    }

    public IReadOnlyList<QueueRow> List()
    {
        var rows = new List<QueueRow>();
        using var connection = OpenConnection();
        using var select = connection.CreateCommand();
        select.CommandText = """
            SELECT q.event_id, e.payload, q.state, q.attempts, q.last_error
            FROM station_queue AS q
            JOIN station_events AS e ON e.event_id = q.event_id
            ORDER BY q.queue_id
            """;
        using var reader = select.ExecuteReader();
        while (reader.Read())
        {
            using var payload = JsonDocument.Parse(reader.GetString(1));
            rows.Add(new QueueRow(
                Guid.Parse(reader.GetString(0)),
                GetRequiredString(payload.RootElement, "productSN"),
                GetRequiredString(payload.RootElement, "testResult"),
                reader.GetString(2),
                reader.GetInt32(3),
                reader.IsDBNull(4) ? null : reader.GetString(4),
                payload.RootElement.Clone()));
        }

        return rows;
    }

    public void AppendLog(string deviceId, string level, string message, string? sensitiveToken = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(deviceId);
        ArgumentException.ThrowIfNullOrWhiteSpace(level);
        ArgumentException.ThrowIfNullOrWhiteSpace(message);

        using var connection = OpenConnection();
        using var command = connection.CreateCommand();
        command.CommandText = """
            INSERT INTO station_logs (log_id, at, level, device_id, message)
            VALUES ($logId, $at, $level, $deviceId, $message)
            """;
        command.Parameters.AddWithValue("$logId", Guid.NewGuid().ToString());
        command.Parameters.AddWithValue("$at", Timestamp(DateTime.UtcNow));
        command.Parameters.AddWithValue("$level", level);
        command.Parameters.AddWithValue("$deviceId", deviceId);
        command.Parameters.AddWithValue("$message", RedactToken(message, sensitiveToken));
        command.ExecuteNonQuery();
    }

    public IReadOnlyList<LogRow> SearchLogs(int limit)
    {
        if (limit < 1) throw new ArgumentOutOfRangeException(nameof(limit));

        var rows = new List<LogRow>();
        using var connection = OpenConnection();
        using var select = connection.CreateCommand();
        select.CommandText = """
            SELECT at, level, device_id, message
            FROM station_logs
            ORDER BY at DESC, log_id DESC
            LIMIT $limit
            """;
        select.Parameters.AddWithValue("$limit", limit);
        using var reader = select.ExecuteReader();
        while (reader.Read())
        {
            rows.Add(new LogRow(
                DateTime.Parse(reader.GetString(0), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind),
                reader.GetString(1),
                reader.GetString(2),
                reader.GetString(3)));
        }

        return rows;
    }

    public IReadOnlyList<QueueRow> SearchHistory(string? productSN, string? workOrderId, int limit)
    {
        if (limit < 1) throw new ArgumentOutOfRangeException(nameof(limit));

        var sn = string.IsNullOrWhiteSpace(productSN) ? null : productSN.Trim();
        var order = string.IsNullOrWhiteSpace(workOrderId) ? null : workOrderId.Trim();
        if (sn is null && order is null)
        {
            throw new ArgumentException("Provide a product SN or a work order ID.");
        }

        var rows = new List<QueueRow>();
        using var connection = OpenConnection();
        using var select = connection.CreateCommand();
        select.CommandText = """
            SELECT e.event_id, e.payload, q.state, q.attempts, q.last_error
            FROM station_events AS e
            LEFT JOIN station_queue AS q ON q.event_id = e.event_id
            WHERE ($sn IS NULL OR json_extract(e.payload, '$.productSN') = $sn)
              AND ($order IS NULL OR json_extract(e.payload, '$.workOrderId') = $order)
            ORDER BY json_extract(e.payload, '$.testTime') DESC, e.event_id DESC
            LIMIT $limit
            """;
        select.Parameters.AddWithValue("$sn", (object?)sn ?? DBNull.Value);
        select.Parameters.AddWithValue("$order", (object?)order ?? DBNull.Value);
        select.Parameters.AddWithValue("$limit", limit);
        using var reader = select.ExecuteReader();
        while (reader.Read())
        {
            using var payload = JsonDocument.Parse(reader.GetString(1));
            rows.Add(new QueueRow(
                Guid.Parse(reader.GetString(0)),
                GetRequiredString(payload.RootElement, "productSN"),
                GetRequiredString(payload.RootElement, "testResult"),
                reader.IsDBNull(2) ? "" : reader.GetString(2),
                reader.IsDBNull(3) ? 0 : reader.GetInt32(3),
                reader.IsDBNull(4) ? null : reader.GetString(4),
                payload.RootElement.Clone()));
        }

        return rows;
    }

    public async Task<bool> UploadNextAsync(HttpClient client, string token, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(client);
        ArgumentException.ThrowIfNullOrWhiteSpace(token);
        cancellationToken.ThrowIfCancellationRequested();

        var attemptId = Guid.NewGuid();
        var next = BeginNextUpload(attemptId);
        if (next is null)
        {
            return false;
        }

        var (eventId, payloadJson) = next.Value;

        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, "api/v1/test-events");
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            request.Headers.Add("X-Attempt-Id", attemptId.ToString("D"));
            request.Content = new StringContent(payloadJson, Encoding.UTF8, "application/json");

            using var response = await client.SendAsync(request, cancellationToken);
            var statusCode = (int)response.StatusCode;

            if (statusCode == 202)
            {
                var body = await response.Content.ReadAsStringAsync(cancellationToken);
                if (ReceiptConfirmsEvent(body, eventId))
                {
                    using var receipt = JsonDocument.Parse(body);
                    CompleteSuccess(eventId, attemptId, receipt.RootElement.GetProperty("receivedAt").GetString()!);
                }
                else
                {
                    // The service may already have stored the event, so the same
                    // event ID is retried until the receipt confirms it.
                    RecordTempFailure(eventId, attemptId, statusCode, "Receipt body does not confirm this event; the upload will be retried.");
                }

                return true;
            }

            var errorBody = await ReadBodyAsync(response, cancellationToken);
            var error = RedactToken(DescribeResponse(statusCode, response.ReasonPhrase, errorBody), token);
            if (statusCode is 400 or 401 or 403 or 409)
            {
                RecordBlocked(eventId, attemptId, statusCode, error);
            }
            else
            {
                RecordTempFailure(eventId, attemptId, statusCode, error);
            }

            return true;
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            MarkAttempt(attemptId, "cancelled", null, null);
            ResetUploadingRow(eventId);
            throw;
        }
        catch (HttpRequestException ex)
        {
            RecordTempFailure(eventId, attemptId, null, RedactToken(Truncate(ex.Message, 500), token));
        }
        catch (TaskCanceledException)
        {
            RecordTempFailure(eventId, attemptId, null, "Upload timed out before the service responded.");
        }
        catch (Exception ex)
        {
            MarkAttempt(attemptId, "failed", null, RedactToken(Truncate(ex.Message, 500), token));
            ResetUploadingRow(eventId);
            throw;
        }

        return true;
    }

    public void Retry(Guid eventId)
    {
        using var connection = OpenConnection();
        using var transaction = connection.BeginTransaction();
        string? state;
        using (var select = connection.CreateCommand())
        {
            select.Transaction = transaction;
            select.CommandText = "SELECT state FROM station_queue WHERE event_id = $eventId";
            select.Parameters.AddWithValue("$eventId", eventId.ToString());
            state = select.ExecuteScalar() as string;
        }

        if (state is null)
        {
            throw new InvalidOperationException($"Event {eventId} is not in the station queue.");
        }

        if (state == "uploading") throw new InvalidOperationException("Upload still in progress.");
        if (state == "accepted")
        {
            throw new InvalidOperationException($"Event {eventId} was already accepted and cannot be retried.");
        }

        using (var command = connection.CreateCommand())
        {
            command.Transaction = transaction;
            command.CommandText = """
                UPDATE station_queue
                SET state = 'pending', attempts = 0, next_retry_at = NULL, last_error = NULL
                WHERE event_id = $eventId
                """;
            command.Parameters.AddWithValue("$eventId", eventId.ToString());
            command.ExecuteNonQuery();
        }

        transaction.Commit();
    }

    private void Initialize()
    {
        using var connection = OpenConnection();
        using var journalMode = connection.CreateCommand();
        journalMode.CommandText = "PRAGMA journal_mode = WAL;";
        journalMode.ExecuteNonQuery();
        using var schema = connection.CreateCommand();
        schema.CommandText = SchemaSql;
        schema.ExecuteNonQuery();
    }

    private void ResetInterruptedUploads()
    {
        using var connection = OpenConnection();
        using var command = connection.CreateCommand();
        command.CommandText = """
            BEGIN IMMEDIATE;
            UPDATE station_upload_attempts SET status='failed', error='Interrupted; receipt unknown' WHERE status='sent';
            UPDATE station_queue SET state='pending' WHERE state='uploading';
            COMMIT;
            """;
        command.ExecuteNonQuery();
    }

    private SqliteConnection OpenConnection()
    {
        var connection = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = databasePath,
            Mode = SqliteOpenMode.ReadWriteCreate,
            Pooling = false,
        }.ToString());
        connection.Open();
        using var pragma = connection.CreateCommand();
        pragma.CommandText = "PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;";
        pragma.ExecuteNonQuery();
        return connection;
    }

    private (Guid EventId, string PayloadJson)? BeginNextUpload(Guid attemptId)
    {
        using var connection = OpenConnection();
        using var transaction = connection.BeginTransaction();

        Guid eventId;
        string payloadJson;
        using (var select = connection.CreateCommand())
        {
            select.Transaction = transaction;
            select.CommandText = """
                SELECT q.event_id, e.payload
                FROM station_queue AS q
                JOIN station_events AS e ON e.event_id = q.event_id
                WHERE q.state = 'pending'
                  AND q.attempts < $maxAttempts
                  AND (q.next_retry_at IS NULL OR q.next_retry_at <= $now)
                ORDER BY q.queue_id
                LIMIT 1
                """;
            select.Parameters.AddWithValue("$maxAttempts", MaxUploadAttempts);
            select.Parameters.AddWithValue("$now", Timestamp(DateTime.UtcNow));
            using var reader = select.ExecuteReader();
            if (!reader.Read())
            {
                return null;
            }

            eventId = Guid.Parse(reader.GetString(0));
            payloadJson = reader.GetString(1);
        }

        using (var update = connection.CreateCommand())
        {
            update.Transaction = transaction;
            update.CommandText = "UPDATE station_queue SET state = 'uploading' WHERE event_id = $eventId";
            update.Parameters.AddWithValue("$eventId", eventId.ToString());
            update.ExecuteNonQuery();
        }

        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = """
            INSERT INTO station_upload_attempts (attempt_id, event_id, status, http_status, error, attempted_at)
            VALUES ($attemptId, $eventId, 'sent', NULL, NULL, $attemptedAt)
            """;
        command.Parameters.AddWithValue("$attemptId", attemptId.ToString());
        command.Parameters.AddWithValue("$eventId", eventId.ToString());
        command.Parameters.AddWithValue("$attemptedAt", Timestamp(DateTime.UtcNow));
        command.ExecuteNonQuery();
        transaction.Commit();
        return (eventId, payloadJson);
    }

    private void MarkAttempt(Guid attemptId, string status, int? httpStatus, string? error)
    {
        using var connection = OpenConnection();
        UpdateAttempt(connection, null, attemptId, status, httpStatus, error);
    }

    private static void UpdateAttempt(
        SqliteConnection connection,
        SqliteTransaction? transaction,
        Guid attemptId,
        string status,
        int? httpStatus,
        string? error)
    {
        using var command = connection.CreateCommand();
        if (transaction is not null)
        {
            command.Transaction = transaction;
        }

        command.CommandText = """
            UPDATE station_upload_attempts
            SET status = $status, http_status = $httpStatus, error = $error
            WHERE attempt_id = $attemptId
            """;
        command.Parameters.AddWithValue("$status", status);
        command.Parameters.AddWithValue("$httpStatus", (object?)httpStatus ?? DBNull.Value);
        command.Parameters.AddWithValue("$error", (object?)error ?? DBNull.Value);
        command.Parameters.AddWithValue("$attemptId", attemptId.ToString());
        command.ExecuteNonQuery();
    }

    private void CompleteSuccess(Guid eventId, Guid attemptId, string receivedAt)
    {
        using var connection = OpenConnection();
        using var transaction = connection.BeginTransaction();
        using (var command = connection.CreateCommand())
        {
            command.Transaction = transaction;
            command.CommandText = """
                UPDATE station_queue
                SET state = 'accepted', attempts = attempts + 1, next_retry_at = NULL, last_error = NULL
                WHERE event_id = $eventId
                """;
            command.Parameters.AddWithValue("$eventId", eventId.ToString());
            command.ExecuteNonQuery();
        }

        UpdateAttempt(connection, transaction, attemptId, "success", 202, null);
        using var receipt = connection.CreateCommand();
        receipt.Transaction = transaction;
        receipt.CommandText = "INSERT INTO station_receipts VALUES ($event,$attempt,$received)";
        receipt.Parameters.AddWithValue("$event", eventId.ToString());
        receipt.Parameters.AddWithValue("$attempt", attemptId.ToString());
        receipt.Parameters.AddWithValue("$received", receivedAt);
        receipt.ExecuteNonQuery();
        transaction.Commit();
    }

    private void RecordTempFailure(Guid eventId, Guid attemptId, int? httpStatus, string error)
        {
            using var connection = OpenConnection();
            using var transaction = connection.BeginTransaction();

            int attempts;
            using (var select = connection.CreateCommand())
            {
                select.Transaction = transaction;
                select.CommandText = "SELECT attempts FROM station_queue WHERE event_id = $eventId";
                select.Parameters.AddWithValue("$eventId", eventId.ToString());
                attempts = Convert.ToInt32(select.ExecuteScalar()) + 1;
            }

            using (var command = connection.CreateCommand())
            {
                command.Transaction = transaction;
                command.CommandText = """
                    UPDATE station_queue
                    SET state = $state, attempts = $attempts, next_retry_at = $nextRetryAt, last_error = $error
                    WHERE event_id = $eventId AND state <> 'accepted'
                    """;
                command.Parameters.AddWithValue("$attempts", attempts);
                command.Parameters.AddWithValue("$state", attempts >= MaxUploadAttempts ? "blocked" : "pending");
                command.Parameters.AddWithValue("$nextRetryAt", Timestamp(DateTime.UtcNow + BackoffDelay(attempts)));
                command.Parameters.AddWithValue("$error", error);
                command.Parameters.AddWithValue("$eventId", eventId.ToString());
                command.ExecuteNonQuery();
            }

            UpdateAttempt(connection, transaction, attemptId, "temp-failed", httpStatus, error);
            transaction.Commit();
        }

    private void RecordBlocked(Guid eventId, Guid attemptId, int httpStatus, string error)
    {
        using var connection = OpenConnection();
        using var transaction = connection.BeginTransaction();
        using (var command = connection.CreateCommand())
        {
            command.Transaction = transaction;
            command.CommandText = """
                UPDATE station_queue
                SET state = 'blocked', attempts = attempts + 1, next_retry_at = NULL, last_error = $error
                WHERE event_id = $eventId AND state <> 'accepted'
                """;
            command.Parameters.AddWithValue("$error", error);
            command.Parameters.AddWithValue("$eventId", eventId.ToString());
            command.ExecuteNonQuery();
        }

        UpdateAttempt(connection, transaction, attemptId, "blocked", httpStatus, error);
        transaction.Commit();
    }

    private void ResetUploadingRow(Guid eventId)
    {
        using var connection = OpenConnection();
        using var command = connection.CreateCommand();
        command.CommandText = "UPDATE station_queue SET state = 'pending' WHERE event_id = $eventId AND state = 'uploading'";
        command.Parameters.AddWithValue("$eventId", eventId.ToString());
        command.ExecuteNonQuery();
    }

    private static bool ReceiptConfirmsEvent(string? body, Guid eventId)
    {
        if (string.IsNullOrWhiteSpace(body))
        {
            return false;
        }

        try
        {
            using var document = JsonDocument.Parse(body);
            var root = document.RootElement;
            return root.ValueKind == JsonValueKind.Object
                && root.TryGetProperty("eventId", out var receivedEventId)
                && receivedEventId.ValueKind == JsonValueKind.String
                && Guid.TryParse(receivedEventId.GetString(), out var parsedEventId)
                && parsedEventId == eventId
                && root.TryGetProperty("receivedAt", out var receivedAt)
                && receivedAt.ValueKind == JsonValueKind.String
                && DateTimeOffset.TryParse(
                    receivedAt.GetString(),
                    CultureInfo.InvariantCulture,
                    DateTimeStyles.RoundtripKind,
                    out _);
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static async Task<string?> ReadBodyAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        try
        {
            return await response.Content.ReadAsStringAsync(cancellationToken);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            return null;
        }
    }

    private static string DescribeResponse(int statusCode, string? reasonPhrase, string? body)
    {
        var reason = string.IsNullOrWhiteSpace(reasonPhrase) ? string.Empty : $" {reasonPhrase}";
        var details = string.IsNullOrWhiteSpace(body) ? string.Empty : $" {Truncate(body.Trim(), 200)}";
        return $"HTTP {statusCode}{reason}{details}";
    }

    private static string Truncate(string value, int maxLength) =>
        value.Length <= maxLength ? value : value[..maxLength] + "...";

    internal static string RedactToken(string message, string? token)
    {
        if (string.IsNullOrEmpty(token))
        {
            return message;
        }

        return message.Replace(token, "[redacted]", StringComparison.Ordinal);
    }

    private static TimeSpan BackoffDelay(int attempts)
    {
        var seconds = Math.Min(300d, Math.Pow(2, attempts - 1));
        return TimeSpan.FromSeconds(seconds);
    }

    private static string Timestamp(DateTime value) => value.ToString("O", CultureInfo.InvariantCulture);

    private static string GetRequiredString(JsonElement payload, string propertyName)
    {
        if (!payload.TryGetProperty(propertyName, out var value) || value.ValueKind != JsonValueKind.String)
        {
            throw new InvalidOperationException($"Payload is missing the string property '{propertyName}'.");
        }

        return value.GetString()!;
    }
}

public sealed record QueueRow(
    Guid EventId,
    string ProductSN,
    string Result,
    string State,
    int Attempts,
    string? LastError,
    JsonElement Payload);

public sealed record LogRow(DateTime Time, string Level, string DeviceId, string Message);
