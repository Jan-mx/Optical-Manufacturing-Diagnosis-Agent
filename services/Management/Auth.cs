using System.Buffers.Text;
using System.Security.Cryptography;
using System.Text;
using Npgsql;

namespace Omda.Management;

public record AuthUser(Guid UserId, string Username, string Role, string? FactoryId, string? LineId, string[] DeviceIds)
{
    public static AuthUser Create(Guid userId, string username, string role, string? factoryId, string? lineId, string[] deviceIds) =>
        new(userId, username, role, factoryId, lineId, deviceIds);
}

public record AuthUserInfo(string Username, string Role, string? FactoryId, string? LineId, string[] DeviceIds);

public record AuthLoginRequest(string Username, string Password);

public record AuthChangePasswordRequest(string Current, string New);

public static class PasswordHasher
{
    public const int Iterations = 100_000;

    public static string Hash(string password)
    {
        Span<byte> salt = stackalloc byte[16];
        RandomNumberGenerator.Fill(salt);
        var hash = Rfc2898DeriveBytes.Pbkdf2(password, salt, Iterations, HashAlgorithmName.SHA256, 32);
        return Format(Convert.ToBase64String(salt), Convert.ToBase64String(hash));
    }

    public static bool Verify(string password, string stored)
    {
        var parts = stored.Split('$', StringSplitOptions.TrimEntries);
        if (parts.Length != 4 ||
            !string.Equals(parts[0], "pbkdf2", StringComparison.Ordinal) ||
            !int.TryParse(parts[1], out var iterations) ||
            iterations < 1 ||
            !Base64.IsValid(parts[2]) ||
            !Base64.IsValid(parts[3]) ||
            Convert.FromBase64String(parts[2]).Length != 16 ||
            Convert.FromBase64String(parts[3]).Length != 32)
        {
            return false;
        }
        var hash = Rfc2898DeriveBytes.Pbkdf2(password, Convert.FromBase64String(parts[2]), iterations, HashAlgorithmName.SHA256, 32);
        return CryptographicOperations.FixedTimeEquals(hash, Convert.FromBase64String(parts[3]));
    }

    public static string Format(string saltBase64, string hashBase64) => $"pbkdf2$100000${saltBase64}${hashBase64}";
}

public static class Token
{
    public static string NewToken()
    {
        Span<byte> token = stackalloc byte[32];
        RandomNumberGenerator.Fill(token);
        return Convert.ToHexString(token);
    }
    public static string Sha256Hex(string value)
    {
        Span<byte> hash = stackalloc byte[32];
        SHA256.HashData(Encoding.UTF8.GetBytes(value), hash);
        return Convert.ToHexString(hash).ToLowerInvariant();
    }
}

public static class AuthApi
{
    public static AuthUser? GetUser(this HttpContext context) => context.Items["user"] as AuthUser;

    public static async Task Initialize(NpgsqlDataSource db, string? password)
    {
        if (password is not { Length: >= 12 }) throw new InvalidOperationException("Missing bootstrap password");
        await using var cmd = db.CreateCommand("""
            INSERT INTO mgmt.users(username,password_hash,role)
            SELECT 'admin',$1,'admin' WHERE NOT EXISTS(SELECT 1 FROM mgmt.users)
            ON CONFLICT(username) DO NOTHING
            """);
        cmd.Parameters.AddWithValue(PasswordHasher.Hash(password));
        await cmd.ExecuteNonQueryAsync();
    }

    public static void Map(WebApplication app, NpgsqlDataSource db)
    {
        app.Use(async (ctx, next) =>
        {
            if (ctx.Request.Path == "/health" || ctx.Request.Path == "/api/v1/auth/login")
            {
                await next();
                return;
            }
            var header = ctx.Request.Headers.Authorization.ToString();
            if (!header.StartsWith("Bearer ", StringComparison.Ordinal) || header.Length != 71)
            {
                ctx.Response.StatusCode = 401;
                return;
            }
            var digest = Token.Sha256Hex(header[7..]);
            await using (var cmd = db.CreateCommand("""
                SELECT u.user_id,username,role,factory_id,line_id,device_ids
                FROM mgmt.sessions s JOIN mgmt.users u USING(user_id)
                WHERE token_hash=$1 AND expires_at>now() AND NOT disabled
                """))
            {
                cmd.Parameters.AddWithValue(digest);
                await using var row = await cmd.ExecuteReaderAsync();
                if (!await row.ReadAsync()) { ctx.Response.StatusCode = 401; return; }
                ctx.Items["user"] = new AuthUser(row.GetGuid(0), row.GetString(1),row.GetString(2),
                    row.GetString(3),row.GetString(4),row.GetFieldValue<string[]>(5));
                ctx.Items["digest"] = digest;
            }
            await next();
        });
        var group = app.MapGroup("/api/v1/auth");
        group.MapGet("/me", (HttpContext ctx) => Results.Ok(ctx.GetUser()));
        group.MapPost("/login", async Task<IResult> (AuthLoginRequest body) =>
        {
            if (body.Username is not { Length: >0 and <=64 } || body.Password is not { Length: >0 and <=128 })
                return Results.Unauthorized();
            await using var conn = await db.OpenConnectionAsync();
            await using var tx = await conn.BeginTransactionAsync();
            await using var cmd = new NpgsqlCommand("SELECT user_id,password_hash FROM mgmt.users WHERE username=$1 AND NOT disabled FOR UPDATE",conn,tx);
            cmd.Parameters.AddWithValue(body.Username);
            Guid id;
            await using (var row = await cmd.ExecuteReaderAsync())
            {
                if (!await row.ReadAsync() || !PasswordHasher.Verify(body.Password,row.GetString(1)))
                    return Results.Unauthorized();
                id = row.GetGuid(0);
            }
            var token = Token.NewToken();
            cmd.Parameters.Clear();
            cmd.CommandText = "INSERT INTO mgmt.sessions(token_hash,user_id,expires_at) VALUES ($1,$2,now()+interval '8 hours')";
            cmd.Parameters.AddWithValue(Token.Sha256Hex(token));
            cmd.Parameters.AddWithValue(id);
            await cmd.ExecuteNonQueryAsync();
            await tx.CommitAsync();
            return Results.Ok(new { token });
        });
        group.MapPost("/logout", async (HttpContext ctx) =>
        {
            await using var cmd = db.CreateCommand("DELETE FROM mgmt.sessions WHERE token_hash=$1");
            cmd.Parameters.AddWithValue((string)ctx.Items["digest"]!);
            await cmd.ExecuteNonQueryAsync();
            return Results.Ok(new { ok=true });
        });
        group.MapPost("/change-password", async Task<IResult> (HttpContext ctx, AuthChangePasswordRequest body) =>
        {
            if (body.New is not {Length: >=12 and <=128} || string.IsNullOrEmpty(body.Current))
                return Results.BadRequest();
            await using var cmd = db.CreateCommand("SELECT password_hash FROM mgmt.users WHERE user_id=$1");
            cmd.Parameters.AddWithValue(ctx.GetUser()!.UserId);
            var old = (string)(await cmd.ExecuteScalarAsync())!;
            if (!PasswordHasher.Verify(body.Current,old)) return Results.Unauthorized();
            cmd.CommandText = """
                WITH changed AS (UPDATE mgmt.users SET password_hash=$2 WHERE user_id=$1 AND password_hash=$3 RETURNING user_id),
                revoked AS (DELETE FROM mgmt.sessions WHERE user_id IN (SELECT user_id FROM changed))
                SELECT count(*) FROM changed
                """;
            cmd.Parameters.AddWithValue(PasswordHasher.Hash(body.New));
            cmd.Parameters.AddWithValue(old);
            return (long)(await cmd.ExecuteScalarAsync())! == 1 ? Results.Ok() : Results.Conflict();
        });
    }
}
