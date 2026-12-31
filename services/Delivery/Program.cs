using System.Security.Cryptography;
using System.Text;
using Npgsql;
using Omda.Delivery;

var builder = WebApplication.CreateBuilder(args);
var role = builder.Configuration["ROLE"];
if (role is not ("publisher" or "mes" or "qms")) throw new InvalidOperationException("Invalid delivery role.");
builder.Services.AddSingleton(_ => NpgsqlDataSource.Create(builder.Configuration["DATABASE"]!));
builder.Services.AddSingleton<BrokerWorker>();
builder.Services.AddHostedService(sp => sp.GetRequiredService<BrokerWorker>());

var app = builder.Build();
app.MapGet("/health", async (BrokerWorker broker, NpgsqlDataSource db, CancellationToken ct) =>
{
    if (!broker.Connected) return Results.StatusCode(503);
    await using var command = db.CreateCommand("SELECT 1");
    await command.ExecuteScalarAsync(ct);
    return Results.Ok(new { status = "ok", role });
});
if (role != "publisher")
{
    EvidenceApi.Map(app, role);
    app.MapGet("/internal/events/{id:guid}", async (Guid id, HttpContext context, NpgsqlDataSource db, CancellationToken ct) =>
    {
        var token = builder.Configuration["TRACE_TOKEN"];
        if (string.IsNullOrEmpty(token) || !CryptographicOperations.FixedTimeEquals(
            Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString()),
            Encoding.UTF8.GetBytes("Bearer " + token))) return Results.Unauthorized();

        await using var command = db.CreateCommand(role == "mes" ? """
            SELECT status, server_version, received_at FROM mes.events WHERE event_id=$1
            """ : """
            SELECT 'recorded', (SELECT count(*) FROM qms.readings WHERE event_id=$1),
                   received_at FROM qms.events WHERE event_id=$1
            """);
        command.Parameters.AddWithValue(id);
        await using var reader = await command.ExecuteReaderAsync(ct);
        if (!await reader.ReadAsync(ct)) return Results.Ok(new { status = "missing" });
        var status = reader.GetString(0);
        long? version = reader.IsDBNull(1) ? null : reader.GetInt64(1);
        var receivedAt = reader.GetDateTime(2);
        return role == "mes" ? Results.Ok(new { status, serverVersion = version, receivedAt })
            : Results.Ok(new { status, channelCount = version, receivedAt });
    });
}
app.Run();
