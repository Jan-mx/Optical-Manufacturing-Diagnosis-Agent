using Npgsql;
using NpgsqlTypes;
using System.Text.Json;

namespace Omda.Delivery;

// Recompute only this process visit. A late predecessor or sibling can change
// which events are supported by evidence, never the facts or their audit log.
public static class MesPolicy
{
    public sealed record Fact(Guid Id, Guid? Parent, long Basis, int Attempt, string Result);
    public sealed record Decision(string Status, long? Version = null);

    public static Dictionary<Guid, Decision> Resolve(IReadOnlyList<Fact> facts)
    {
        var byId = facts.ToDictionary(f => f.Id);
        var outcomes = facts.ToDictionary(f => f.Id, f => new Decision(RequiresParent(f) ? "pending" : "review"));
        bool RequiresParent(Fact fact)
        {
            HashSet<Guid> seen = [];
            while (fact.Parent is Guid p && seen.Add(p))
            {
                if (!byId.TryGetValue(p, out var predecessor)) return true;
                fact = predecessor;
            }
            return false;
        }
        Fact? parent = null;
        long version = 0;
        while (true)
        {
            var candidates = facts.Where(f => f.Parent == parent?.Id && f.Basis == version &&
                (parent != null || f.Attempt == 1)).ToArray();
            if (candidates.Length == 0) break;
            if (candidates.Length > 1)
            {
                foreach (var sibling in candidates) outcomes[sibling.Id] = new("disputed");
                if (parent != null) outcomes[parent.Id] = new("history", version);
                break;
            }
            var next = candidates[0];
            if (next.Result == "PENDING" || parent is { Result: "PASS" }) break;
            if (parent != null) outcomes[parent.Id] = new("history", version);
            outcomes[next.Id] = new("effective", ++version);
            parent = next;
        }
        return outcomes;
    }

    public static async Task ApplyAsync(NpgsqlConnection connection, NpgsqlTransaction transaction,
        Guid eventId, CancellationToken ct)
    {
        await using var find = new NpgsqlCommand("SELECT payload FROM mes.events WHERE event_id=$1",
            connection, transaction);
        find.Parameters.AddWithValue(eventId);
        var payload = JsonSerializer.Deserialize<JsonElement>((string)(await find.ExecuteScalarAsync(ct))!);
        var key = new[] { "factoryId", "workOrderId", "productSN", "processCode" }
            .Select(field => payload.GetProperty(field).GetString()!).ToArray();
        var visit = (int)payload.GetProperty("routeVisit").GetDecimal();
        var resultKey = string.Join('|', key) + "|" + visit;
        await using var gate = new NpgsqlCommand("SELECT pg_advisory_xact_lock(hashtextextended($1,0))",
            connection, transaction);
        gate.Parameters.AddWithValue(resultKey);
        await gate.ExecuteNonQueryAsync(ct);

        await using var load = new NpgsqlCommand("""
            SELECT event_id,(payload->>'previousEventId')::uuid,(payload->>'baseVersion')::numeric::bigint,
                   (payload->>'attemptNo')::numeric::int,payload->>'testResult',status,server_version
            FROM mes.events WHERE payload->>'factoryId'=$1 AND payload->>'workOrderId'=$2
                AND payload->>'productSN'=$3 AND payload->>'processCode'=$4
                AND (payload->>'routeVisit')::numeric=$5 FOR UPDATE
            """, connection, transaction);
        foreach (var part in key) load.Parameters.AddWithValue(part);
        load.Parameters.AddWithValue(visit);
        List<Fact> facts = [];
        Dictionary<Guid, Decision> previous = [];
        await using (var reader = await load.ExecuteReaderAsync(ct))
        {
            while (await reader.ReadAsync(ct))
            {
                var id = reader.GetGuid(0);
                facts.Add(new(id, reader.IsDBNull(1) ? null : reader.GetGuid(1),
                    reader.GetInt64(2), reader.GetInt32(3), reader.GetString(4)));
                previous[id] = new(reader.GetString(5), reader.IsDBNull(6) ? null : reader.GetInt64(6));
            }
        }

        var decisions = Resolve(facts);
        foreach (var (id, decision) in decisions)
        {
            if (id != eventId && previous[id] == decision) continue;
            await using var update = new NpgsqlCommand("""
                WITH changed AS (
                  UPDATE mes.events SET status=$2, server_version=$3 WHERE event_id=$1
                  RETURNING event_id,status,server_version
                ) INSERT INTO mes.transitions(event_id,status,server_version) SELECT * FROM changed
                """, connection, transaction);
            update.Parameters.AddWithValue(id);
            update.Parameters.AddWithValue(decision.Status);
            update.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)decision.Version ?? DBNull.Value);
            await update.ExecuteNonQueryAsync(ct);
        }

        if (decisions.Values.Any(d => d.Status == "disputed"))
        {
            // Freeze the previous pointer for audit only. It is no longer authoritative.
            await using var freeze = new NpgsqlCommand(
                "UPDATE mes.current_results SET disputed=true WHERE result_key=$1", connection, transaction);
            freeze.Parameters.AddWithValue(resultKey);
            await freeze.ExecuteNonQueryAsync(ct);
            return;
        }
        var current = decisions.SingleOrDefault(row => row.Value.Status == "effective");
        if (current.Value is null || previous[current.Key] == current.Value) return;
        await using var advance = new NpgsqlCommand("""
            INSERT INTO mes.current_results(result_key,event_id,server_version) VALUES ($1,$2,$3)
            ON CONFLICT(result_key) DO UPDATE SET event_id=$2,server_version=$3
            WHERE NOT mes.current_results.disputed AND mes.current_results.server_version=$4
            """, connection, transaction);
        advance.Parameters.AddWithValue(resultKey);
        advance.Parameters.AddWithValue(current.Key);
        advance.Parameters.AddWithValue(current.Value.Version!.Value);
        advance.Parameters.AddWithValue(previous.Values.SingleOrDefault(d => d.Status == "effective")?.Version ?? 0L);
        if (await advance.ExecuteNonQueryAsync(ct) != 1)
            throw new InvalidOperationException("Concurrent MES version change.");
    }
}
