using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Npgsql;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

internal static class StationAccess
{
    internal static bool HasToken(HttpContext context, string key)
    {
        var token = context.RequestServices.GetRequiredService<IConfiguration>()[key];
        return !string.IsNullOrEmpty(token) && CryptographicOperations.FixedTimeEquals(
            Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString()),
            Encoding.UTF8.GetBytes("Bearer " + token));
    }

    internal static string? Authenticate(HttpContext context) =>
        HasToken(context, "STATION_ONE_TOKEN") ? "SIM-01" :
        HasToken(context, "STATION_TWO_TOKEN") ? "SIM-02" :
        HasToken(context, "STATION_THREE_TOKEN") ? "SIM-03" : null;
}

internal static class Timeline
{
    public static async Task<IResult> Get(Guid id, HttpContext context, IConfiguration config,
        NpgsqlDataSource db, IHttpClientFactory http, CancellationToken ct)
    {
        if (!StationAccess.HasToken(context, "TIMELINE_TOKEN")) return Results.Unauthorized();
        DateTime receivedAt;
        JsonElement attempts, deliveries, publications;
        try
        {
            await using var command = db.CreateCommand("""
                SELECT received_at,
                  (SELECT jsonb_agg(jsonb_build_object('attemptId',attempt_id,'outcome',outcome,
                      'at',created_at) ORDER BY created_at) FROM intake.attempts WHERE event_id=$1),
                  (SELECT jsonb_agg(jsonb_build_object('destination',destination,'publishedAt',published_at,
                      'attempts',attempts,'lastError',last_error) ORDER BY destination)
                      FROM intake.outbox WHERE event_id=$1),
                  (SELECT COALESCE(jsonb_agg(jsonb_build_object('deliveryId',delivery_id,'destination',destination,
                      'outcome',outcome,'at',created_at) ORDER BY created_at),'[]'::jsonb)
                      FROM intake.deliveries WHERE event_id=$1)
                FROM intake.events WHERE event_id=$1
                """);
            command.Parameters.AddWithValue(id);
            await using var reader = await command.ExecuteReaderAsync(ct);
            if (!await reader.ReadAsync(ct)) return Results.NotFound();
            receivedAt = reader.GetDateTime(0);
            attempts = reader.GetFieldValue<JsonElement>(1);
            deliveries = reader.GetFieldValue<JsonElement>(2);
            publications = reader.GetFieldValue<JsonElement>(3);
        }
        catch (NpgsqlException) { return Results.StatusCode(503); }

        using var client = http.CreateClient("trace");
        client.DefaultRequestHeaders.Authorization = new("Bearer", config["TRACE_TOKEN"]);
        var results = await Task.WhenAll(ReadAsync("mes"), ReadAsync("qms"));
        return Results.Ok(new { eventId = id, receivedAt, observedAt = DateTime.UtcNow,
            attempts = attempts.GetArrayLength(), uploads = attempts, deliveries, publications,
            mes = results[0], qms = results[1] });

        async Task<object> ReadAsync(string source)
        {
            try
            {
                return await client.GetFromJsonAsync<JsonElement>($"http://{source}:8080/internal/events/{id}", ct);
            }
            catch (Exception e) when (!ct.IsCancellationRequested &&
                e is HttpRequestException or OperationCanceledException or JsonException)
            {
                return new { status = "unavailable" };
            }
        }
    }
}
