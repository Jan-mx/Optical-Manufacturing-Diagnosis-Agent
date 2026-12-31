using System.Text.RegularExpressions;
using Npgsql;

namespace Omda.Management;

public sealed record UserRecord(
    Guid UserId,
    string Username,
    string Role,
    string? FactoryId,
    string? LineId,
    string[] DeviceIds,
    bool Disabled);

public sealed record CreateUserRequest(
    string Username,
    string Password,
    string Role,
    string? FactoryId,
    string? LineId,
    string[]? DeviceIds);

public sealed record ResetPasswordRequest(string Password);

public static class UsersApi
{
    private static readonly string[] Roles =
    [
        "admin", "process_engineer", "quality_engineer", "backend_dev",
        "station_dev", "maintenance", "it_ops", "simulator"
    ];
    private static readonly Regex UsernamePattern = new("^[A-Za-z0-9._-]{3,64}$", RegexOptions.Compiled);

    public static void Map(WebApplication app, Func<NpgsqlDataSource?> dataSourceFactory)
    {
        app.MapGet("/api/v1/users", async (HttpContext context, CancellationToken ct) =>
        {
            var auth = context.GetUser();
            if (auth is null) return Results.Unauthorized();
            if (auth.Role != "admin") return Results.StatusCode(403);
            return await ExecuteAsync(dataSourceFactory, context, async (connection, _, cancellationToken) =>
            {
                await using var command = connection.CreateCommand();
                command.CommandText = """
                    SELECT user_id, username, role, factory_id, line_id, device_ids, disabled
                    FROM mgmt.users
                    ORDER BY username
                    """;
                await using var reader = await command.ExecuteReaderAsync(cancellationToken);
                var items = new List<UserRecord>();
                while (await reader.ReadAsync(cancellationToken))
                {
                    items.Add(new(
                        reader.GetGuid(0),
                        reader.GetString(1),
                        reader.GetString(2),
                        reader.IsDBNull(3) ? null : reader.GetString(3),
                        reader.IsDBNull(4) ? null : reader.GetString(4),
                        reader.GetFieldValue<string[]>(5),
                        reader.GetBoolean(6)));
                }
                return Results.Ok(items);
            });
        });

        app.MapPost("/api/v1/users", async (HttpContext context, CreateUserRequest request, CancellationToken ct) =>
        {
            var auth = context.GetUser();
            if (auth is null) return Results.Unauthorized();
            if (auth.Role != "admin") return Results.StatusCode(403);
            if (request.DeviceIds?.Length > 0)
            {
                if (request.DeviceIds.Any(id => id is not ("SIM-01" or "SIM-02" or "SIM-03"))) return Results.BadRequest();
                if (request.DeviceIds.Any(string.IsNullOrWhiteSpace) || request.DeviceIds.Distinct().Count() != request.DeviceIds.Length)
                {
                    return Results.BadRequest();
                }
            }
            if (string.IsNullOrEmpty(request.Username) || !UsernamePattern.IsMatch(request.Username)) return Results.BadRequest();
            if (request.Password is not { Length: >= 12 and <= 128 }) return Results.BadRequest();
            if (!Roles.Contains(request.Role)) return Results.BadRequest();
            return await ExecuteAsync(dataSourceFactory, context, async (connection, _, cancellationToken) =>
            {
                await using var command = connection.CreateCommand();
                command.CommandText = """
                    INSERT INTO mgmt.users (user_id, username, password_hash, role, factory_id, line_id, device_ids, disabled, created_at)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, false, now())
                    ON CONFLICT (username) DO NOTHING
                    RETURNING user_id, username, role, factory_id, line_id, device_ids, disabled
                    """;
                command.Parameters.AddWithValue(Guid.NewGuid());
                command.Parameters.AddWithValue(request.Username);
                command.Parameters.AddWithValue(PasswordHasher.Hash(request.Password));
                command.Parameters.AddWithValue(request.Role);
                command.Parameters.AddWithValue(string.IsNullOrWhiteSpace(request.FactoryId) ? "SIM" : request.FactoryId);
                command.Parameters.AddWithValue(string.IsNullOrWhiteSpace(request.LineId) ? "L2" : request.LineId);
                command.Parameters.AddWithValue(request.DeviceIds ?? []);
                await using var reader = await command.ExecuteReaderAsync(cancellationToken);
                if (!await reader.ReadAsync(cancellationToken)) return Results.Conflict();
                return Results.Created($"/api/v1/users/{reader.GetGuid(0)}", new UserRecord(
                    reader.GetGuid(0), reader.GetString(1), reader.GetString(2),
                    reader.IsDBNull(3) ? null : reader.GetString(3), reader.IsDBNull(4) ? null : reader.GetString(4),
                    reader.GetFieldValue<string[]>(5), reader.GetBoolean(6)));
            });
        });

        MapUserState(app, dataSourceFactory, "disable", "true");
        MapUserState(app, dataSourceFactory, "enable", "false");

        app.MapPost("/api/v1/users/{id:guid}/reset-password",
            async (HttpContext context, Guid id, ResetPasswordRequest request, CancellationToken ct) =>
        {
            var auth = context.GetUser();
            if (auth is null) return Results.Unauthorized();
            if (auth.Role != "admin") return Results.StatusCode(403);
            if (request.Password is not { Length: >= 12 and <= 128 }) return Results.BadRequest();
            return await ExecuteAsync(dataSourceFactory, context, async (connection, _, cancellationToken) =>
            {
                await using var command = connection.CreateCommand();
                command.CommandText = """
                    WITH revoked AS (DELETE FROM mgmt.sessions WHERE user_id=$2)
                    UPDATE mgmt.users
                    SET password_hash=$1
                    WHERE user_id=$2
                    RETURNING username
                    """;
                command.Parameters.AddWithValue(PasswordHasher.Hash(request.Password));
                command.Parameters.AddWithValue(id);
                return await command.ExecuteScalarAsync(cancellationToken) is string
                    ? Results.Ok(new { updated = true })
                    : Results.NotFound();
            });
        });
    }

    private static void MapUserState(
        WebApplication app,
        Func<NpgsqlDataSource?> dataSourceFactory,
        string action,
        string disabledValue)
    {
        app.MapPost($"/api/v1/users/{{id:guid}}/{action}", async (HttpContext context, Guid id, CancellationToken ct) =>
        {
            var auth = context.GetUser();
            if (auth is null) return Results.Unauthorized();
            if (auth.Role != "admin") return Results.StatusCode(403);
            if (auth.UserId == id) return Results.StatusCode(403);
            return await ExecuteAsync(dataSourceFactory, context, async (connection, _, cancellationToken) =>
            {
                await using var command = connection.CreateCommand();
                command.CommandText = $"WITH revoked AS (DELETE FROM mgmt.sessions WHERE user_id=$1) UPDATE mgmt.users SET disabled={disabledValue} WHERE user_id=$1 RETURNING username";
                command.Parameters.AddWithValue(id);
                return await command.ExecuteScalarAsync(cancellationToken) is string ? Results.Ok(new { updated = true }) : Results.NotFound();
            });
        });
    }

    private static async Task<IResult> ExecuteAsync(
        Func<NpgsqlDataSource?> dataSourceFactory,
        HttpContext context,
        Func<NpgsqlConnection, AuthUser, CancellationToken, Task<IResult>> action)
    {
        var source = dataSourceFactory();
        if (source is null) return Results.Problem("Management database is not configured.");
        try
        {
            var connection = await source.OpenConnectionAsync(context.RequestAborted);
            await using var disposable = connection;
            var auth = context.GetUser()!;
            return await action(connection, auth, context.RequestAborted);
        }
        catch (PostgresException exception) when (exception.SqlState == "42P01")
        {
            return Results.Problem("Management database migration is missing.");
        }
    }

}
