using Npgsql;
using System.Text.RegularExpressions;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

public sealed record TestFact(Guid EventId, string ProductSN, string ProcessCode, int RouteVisit,
    Guid? PreviousEventId, long BaseVersion, string TestResult, DateTime TestTime, string DeviceId,
    string RuleVersion, string[] Readings, int AttemptNo = 1);
public sealed record MesFact(Guid EventId, string ProductSN, string ProcessCode, int RouteVisit,
    string Status, long? ServerVersion);
public sealed record QueueFact(Guid EventId, string State, int Attempts, bool TimedOut);
public sealed record Snapshot(string WorkOrderId, DateTime AsOf, DateTime? StationAt, bool StationComplete,
    TestFact[] Tests, Guid[]? Received, QueueFact[] Queue, MesFact[]? Mes, Guid[]? Quality, string[] Warnings,
    Guid[]? MesRejected = null, Guid[]? PreviousMissing = null, RuleChange? Change = null);
public sealed record Finding(string Kind, string Level, string ProductSN, Guid EventId, string Summary,
    string NextStep, Guid? ActualEventId = null);
public sealed record Comparison(int Tests, int Keys, int Retests, int? Matched, int? MesEffective,
    Finding[] Findings, string[] Warnings);

internal static class Investigation
{
    internal static void Map(WebApplication app)
    {
        var api = app.MapGroup("/api/v1/investigations");
        api.AddEndpointFilter(async (invocation, next) =>
        {
            if (!StationAccess.HasToken(invocation.HttpContext, "TIMELINE_TOKEN"))
                return Results.Unauthorized();
            try { return await next(invocation); }
            catch (KeyNotFoundException) { return Results.NotFound(); }
            catch (InvalidDataException) { return Results.UnprocessableEntity(); }
            catch (NpgsqlException) { return Results.StatusCode(503); }
        });
        api.MapGet("/orders", (NpgsqlDataSource db, CancellationToken ct) => LiveSource.Orders(db, ct));
        api.MapGet("/{source}/{order}", async (string source, string order, NpgsqlDataSource db,
            IHttpClientFactory http, IConfiguration config, CancellationToken ct) =>
        {
            if (!Regex.IsMatch(order, @"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\z")) return Results.BadRequest();
            Snapshot snapshot;
            if (source == "live")
                snapshot = await LiveSource.Read(order, DateTime.UtcNow, db, http, config, ct);
            else if (source is "demo" or "stale" && order == DemoSnapshot.Order)
                snapshot = DemoSnapshot.Create(source == "stale");
            else return Results.NotFound();
            return Results.Ok(new { snapshot, comparison = Reconcile.Run(snapshot) });
        });
    }
}
