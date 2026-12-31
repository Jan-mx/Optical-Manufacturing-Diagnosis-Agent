using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using Npgsql;

namespace Omda.Delivery;

// Read-only work order evidence for the diagnosis service. The result set is
// limited to the simulated factory and a caller-provided UTC cutoff.
public static class EvidenceApi
{
    private const string FactoryId = "SIM";
    private const string LineId = "L2";
    private const string StationId = "S3";
    private const int MaxEvents = 500;
    private const int MaxReadingsPerEvent = 8;

    private sealed record EvidenceRow(
        Guid EventId,
        string? Status,
        long? ServerVersion,
        DateTime ReceivedAt,
        string ProductSN,
        string ProcessCode,
        int RouteVisit,
        List<string> Channels);

    public static void Map(WebApplication app, string role)
    {
        if (role is not ("mes" or "qms")) throw new InvalidOperationException("Invalid delivery role.");
        var table = role == "mes" ? "mes.events" : "qms.events";

        app.MapGet("/internal/work-orders/{order}", async (string order, string? asOf,
            HttpContext context, NpgsqlDataSource db, CancellationToken ct) =>
        {
            var token = app.Configuration["TRACE_TOKEN"];
            if (string.IsNullOrEmpty(token) || !CryptographicOperations.FixedTimeEquals(
                Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString()),
                Encoding.UTF8.GetBytes("Bearer " + token)))
            {
                return Results.Unauthorized();
            }

            if (asOf is null)
            {
                return Results.Json(new { code = "INVALID_ASOF" },
                    statusCode: StatusCodes.Status400BadRequest);
            }

            if (!DateTimeOffset.TryParse(asOf, CultureInfo.InvariantCulture,
                DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal,
                out var parsedAsOf))
            {
                return Results.Json(new { code = "INVALID_ASOF" },
                    statusCode: StatusCodes.Status400BadRequest);
            }

            var cutoff = parsedAsOf.UtcDateTime;
            try
            {
                await using var connection = await db.OpenConnectionAsync(ct);
                var commandText = @$"
                    WITH selected AS (
                        SELECT event_id
                        FROM {table}
                        WHERE payload->>'factoryId'=$1 AND payload->>'workOrderId'=$2
                            AND payload->>'lineId'=$3 AND payload->>'stationId'=$4
                            AND payload->>'testTime' IS NOT NULL
                            AND (payload->>'testTime')::timestamptz <= $5
                            AND received_at <= $5
                        ORDER BY payload->>'testTime', event_id
                        LIMIT $6
                    )
                    SELECT e.event_id,
                           {(role == "mes" ? "e.status" : "'recorded'::text")},
                           {(role == "mes" ? "e.server_version" : "NULL::bigint")},
                           e.received_at,
                           e.payload->>'productSN',
                           e.payload->>'processCode',
                           (e.payload->>'routeVisit')::numeric::int,
                           c.item->>'value'
                    FROM {table} e
                    JOIN selected USING (event_id)
                    CROSS JOIN jsonb_array_elements(e.payload->'channels')
                        WITH ORDINALITY AS c(item, ordinal)
                    ORDER BY e.payload->>'testTime', e.event_id, c.ordinal";

                await using var command = new NpgsqlCommand(commandText, connection);
                command.Parameters.AddWithValue(FactoryId);
                command.Parameters.AddWithValue(order);
                command.Parameters.AddWithValue(LineId);
                command.Parameters.AddWithValue(StationId);
                command.Parameters.AddWithValue(cutoff);
                command.Parameters.AddWithValue(MaxEvents + 1);

                var rows = new List<EvidenceRow>();
                await using var reader = await command.ExecuteReaderAsync(ct);
                while (await reader.ReadAsync(ct))
                {
                    var id = reader.GetGuid(0);
                    if (rows.Count == 0 || rows[^1].EventId != id)
                    {
                        rows.Add(new(
                            id,
                            role == "mes" ? reader.GetString(1) : "recorded",
                            role == "mes" && !reader.IsDBNull(2) ? reader.GetInt64(2) : null,
                            DateTime.SpecifyKind(reader.GetDateTime(3), DateTimeKind.Utc),
                            reader.GetString(4),
                            reader.GetString(5),
                            reader.GetInt32(6),
                            []));
                    }

                    var current = rows[^1];
                    if (current.Channels.Count >= MaxReadingsPerEvent)
                        throw new InvalidDataException("EVENT_DETAIL_OVERFLOW");
                    current.Channels.Add(reader.GetString(7));
                }

                if (rows.Count > MaxEvents) throw new InvalidDataException("TOO_MANY_EVENTS");
                if (rows.Any(row => row.Channels.Count != MaxReadingsPerEvent))
                    throw new InvalidDataException("EVENT_DETAIL_INCOMPLETE");
                if (rows.Count == 0) return Results.NotFound();

                return Results.Ok(new
                {
                    workOrderId = order,
                    asOf = cutoff,
                    role,
                    events = rows.Select(row => new
                    {
                        row.EventId,
                        row.ProductSN,
                        row.ProcessCode,
                        row.RouteVisit,
                        row.Status,
                        row.ServerVersion,
                        row.ReceivedAt,
                        Channels = row.Channels.ToArray()
                    })
                });
            }
            catch (InvalidDataException) { return Results.UnprocessableEntity(); }
            catch (NpgsqlException)
            {
                return Results.Json(new { code = "DELIVERY_UNAVAILABLE", retryable = true },
                    statusCode: StatusCodes.Status503ServiceUnavailable);
            }
        });
    }
}
