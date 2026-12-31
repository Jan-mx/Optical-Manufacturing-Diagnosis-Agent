using Npgsql;
using Optical.Manufacturing.Diagnosis.Ingestion;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddSingleton(_ => NpgsqlDataSource.Create(
    builder.Configuration["DATABASE"] ?? "Host=localhost;Database=omda_intake;Username=omda_intake;Timeout=2"));
builder.Services.AddHttpClient("trace", client => client.Timeout = TimeSpan.FromSeconds(2))
    .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false });

var app = builder.Build();

app.MapGet("/health", () => Results.Ok(new { status = "ok" }));
app.MapPost("/api/v1/test-events", Intake.Submit);
app.MapGet("/api/v1/events/{id:guid}/timeline", Timeline.Get);
Investigation.Map(app);
Trace.Map(app);

app.Run();

public partial class Program { }
