using System.Text.Json;
using Npgsql;
using NpgsqlTypes;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

public static class Intake
{
    private const int MaxPayloadBytes = 64 * 1024;
    private const string FactoryId = "SIM";
    private const string LineId = "L2";
    private const string StationId = "S3";

    public static async Task<IResult> Submit(
        HttpContext context,
        NpgsqlDataSource db,
        CancellationToken ct)
    {
        var deviceId = StationAccess.Authenticate(context);
        if (deviceId is null)
        {
            return Failure(StatusCodes.Status401Unauthorized);
        }

        if (!context.Request.Headers.TryGetValue("X-Attempt-Id", out var attemptHeader) ||
            !Guid.TryParse(attemptHeader.ToString(), out var attemptId) ||
            attemptId == Guid.Empty)
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        if (!context.Request.HasJsonContentType())
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        if (context.Request.ContentLength is { } contentLength && contentLength > MaxPayloadBytes)
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        byte[] body;
        try
        {
            body = await ReadBodyAsync(context.Request.Body, ct);
        }
        catch (InvalidOperationException)
        {
            return Failure(StatusCodes.Status400BadRequest);
        }
        catch (IOException)
        {
            return Unavailable();
        }

        JsonElement payload;
        try
        {
            using var document = JsonDocument.Parse(body, new JsonDocumentOptions
            {
                AllowTrailingCommas = false,
                CommentHandling = JsonCommentHandling.Disallow,
                MaxDepth = 64
            });
            payload = document.RootElement.Clone();
        }
        catch (JsonException)
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        if (HasDuplicateProperties(payload) || !Omda.Contracts.EventSchema.Matches(payload))
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        if (!string.Equals(payload.GetProperty("deviceId").GetString(), deviceId, StringComparison.Ordinal) ||
            !string.Equals(payload.GetProperty("factoryId").GetString(), FactoryId, StringComparison.Ordinal) ||
            !string.Equals(payload.GetProperty("lineId").GetString(), LineId, StringComparison.Ordinal) ||
            !string.Equals(payload.GetProperty("stationId").GetString(), StationId, StringComparison.Ordinal))
        {
            return Failure(StatusCodes.Status403Forbidden);
        }

        if (!Guid.TryParse(payload.GetProperty("eventId").GetString(), out var eventId))
        {
            return Failure(StatusCodes.Status400BadRequest);
        }

        var payloadJson = payload.GetRawText();

        try
        {
            await using var connection = await db.OpenConnectionAsync(ct);
            await using var transaction = await connection.BeginTransactionAsync(ct);

            await using var insertEvent = new NpgsqlCommand("""
                INSERT INTO intake.events (event_id, payload)
                VALUES (@event_id, @payload)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING received_at;
                """, connection, transaction);
            insertEvent.Parameters.AddWithValue("event_id", NpgsqlDbType.Uuid, eventId);
            insertEvent.Parameters.AddWithValue("payload", NpgsqlDbType.Jsonb, payloadJson);

            var insertedAt = await insertEvent.ExecuteScalarAsync(ct);
            if (insertedAt is DateTime insertedReceivedAt)
            {
                await InsertOutboxAsync(connection, transaction, eventId, ct);
                await InsertAttemptAsync(
                    connection, transaction, eventId, attemptId, deviceId, "accepted", ct);
                await transaction.CommitAsync(ct);
                return Accepted(eventId, insertedReceivedAt);
            }

            await using var selectExisting = new NpgsqlCommand("""
                SELECT received_at, payload = @payload
                FROM intake.events
                WHERE event_id = @event_id;
                """, connection, transaction);
            selectExisting.Parameters.AddWithValue("event_id", NpgsqlDbType.Uuid, eventId);
            selectExisting.Parameters.AddWithValue("payload", NpgsqlDbType.Jsonb, payloadJson);

            await using var reader = await selectExisting.ExecuteReaderAsync(ct);
            if (!await reader.ReadAsync(ct))
            {
                return Unavailable();
            }

            var existingReceivedAt = reader.GetDateTime(0);
            var samePayload = reader.GetBoolean(1);
            await reader.CloseAsync();

            await InsertAttemptAsync(
                connection,
                transaction,
                eventId,
                attemptId,
                deviceId,
                samePayload ? "retry" : "conflict",
                ct);
            await transaction.CommitAsync(ct);

            return samePayload
                ? Accepted(eventId, existingReceivedAt)
                : Failure(StatusCodes.Status409Conflict);
        }
        catch (NpgsqlException)
        {
            return Unavailable();
        }
    }

    private static async Task<byte[]> ReadBodyAsync(Stream body, CancellationToken ct)
    {
        using var buffer = new MemoryStream();
        var chunk = new byte[8192];
        int read;
        while ((read = await body.ReadAsync(chunk.AsMemory(0, chunk.Length), ct)) > 0)
        {
            if (buffer.Length + read > MaxPayloadBytes)
            {
                throw new InvalidOperationException("Payload exceeds the intake size limit.");
            }

            await buffer.WriteAsync(chunk.AsMemory(0, read), ct);
        }

        return buffer.ToArray();
    }

    private static bool HasDuplicateProperties(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var property in element.EnumerateObject())
            {
                if (!names.Add(property.Name) || HasDuplicateProperties(property.Value))
                {
                    return true;
                }
            }
        }
        else if (element.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in element.EnumerateArray())
            {
                if (HasDuplicateProperties(item))
                {
                    return true;
                }
            }
        }

        return false;
    }

    private static async Task InsertOutboxAsync(
        NpgsqlConnection connection,
        NpgsqlTransaction transaction,
        Guid eventId,
        CancellationToken ct)
    {
        await using var command = new NpgsqlCommand("""
            INSERT INTO intake.outbox (event_id, destination)
            SELECT @event_id, destination
            FROM UNNEST(ARRAY['mes', 'qms']::text[]) AS destination;
            """, connection, transaction);
        command.Parameters.AddWithValue("event_id", NpgsqlDbType.Uuid, eventId);
        await command.ExecuteNonQueryAsync(ct);
    }

    private static async Task InsertAttemptAsync(
        NpgsqlConnection connection,
        NpgsqlTransaction transaction,
        Guid eventId,
        Guid attemptId,
        string deviceId,
        string outcome,
        CancellationToken ct)
    {
        await using var command = new NpgsqlCommand("""
            INSERT INTO intake.attempts (event_id, attempt_id, device_id, outcome)
            VALUES (@event_id, @attempt_id, @device_id, @outcome)
            ON CONFLICT (event_id, attempt_id) DO NOTHING;
            """, connection, transaction);
        command.Parameters.AddWithValue("event_id", NpgsqlDbType.Uuid, eventId);
        command.Parameters.AddWithValue("attempt_id", NpgsqlDbType.Uuid, attemptId);
        command.Parameters.AddWithValue("device_id", deviceId);
        command.Parameters.AddWithValue("outcome", outcome);
        await command.ExecuteNonQueryAsync(ct);
    }

    private static IResult Accepted(Guid eventId, DateTime receivedAt) =>
        Results.Json(
            new
            {
                eventId = eventId.ToString("D"),
                receivedAt = DateTime.SpecifyKind(receivedAt, DateTimeKind.Utc)
            },
            statusCode: StatusCodes.Status202Accepted);

    private static IResult Failure(int statusCode) =>
        Results.Json(
            new
            {
                code = statusCode switch
                {
                    StatusCodes.Status400BadRequest => "INVALID_EVENT",
                    StatusCodes.Status401Unauthorized => "UNAUTHENTICATED",
                    StatusCodes.Status403Forbidden => "OUT_OF_SCOPE",
                    StatusCodes.Status409Conflict => "ID_PAYLOAD_CONFLICT",
                    _ => "UNAVAILABLE"
                },
                retryable = statusCode == StatusCodes.Status503ServiceUnavailable
            },
            statusCode: statusCode);

    private static IResult Unavailable() => Failure(StatusCodes.Status503ServiceUnavailable);
}
