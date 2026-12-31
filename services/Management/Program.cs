using Npgsql;
using Omda.Management;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddProblemDetails();

await using var dataSource = NpgsqlDataSource.Create(builder.Configuration["DATABASE"] ?? throw new InvalidOperationException());
await AuthApi.Initialize(dataSource,builder.Configuration["MGMT_ADMIN_PASSWORD"]);

var app = builder.Build();
app.UseExceptionHandler();
app.UseStatusCodePages();
app.MapGet("/health", () => Results.Ok(new { status = "ok" }));
AuthApi.Map(app, dataSource);
UsersApi.Map(app, () => dataSource);
RulesApi.Map(app, () => dataSource);
app.Run();
