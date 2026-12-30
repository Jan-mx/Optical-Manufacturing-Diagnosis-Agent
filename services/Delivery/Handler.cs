using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Omda.Contracts;

namespace Omda.Delivery;

internal static class Handler
{
    public static async Task ApplyAsync(NpgsqlDataSource db, JsonElement payload, CancellationToken ct)
    {
        if (!EventSchema.Matches(payload)) throw new InvalidDataException("Invalid test event");
        var mes = Environment.GetEnvironmentVariable("ROLE") == "mes";
        var table = mes ? "mes.events" : "qms.events";
        var id = payload.GetProperty("eventId").GetGuid();
        await using var connection = await db.OpenConnectionAsync(ct);
        await using var transaction = await connection.BeginTransactionAsync(ct);
        await using var insert = new NpgsqlCommand(
            $"INSERT INTO {table}(event_id,payload) VALUES ($1,$2) ON CONFLICT DO NOTHING",
            connection, transaction);
        insert.Parameters.AddWithValue(id);
        insert.Parameters.AddWithValue(NpgsqlDbType.Jsonb, payload.GetRawText());
        if (await insert.ExecuteNonQueryAsync(ct) == 0)
        {
            insert.CommandText = $"SELECT payload=$2 FROM {table} WHERE event_id=$1";
            if (await insert.ExecuteScalarAsync(ct) is not true)
                throw new InvalidDataException("Event ID reused with another payload");
        }
        else if (mes)
        {
            await MesPolicy.ApplyAsync(connection, transaction, id, ct);
        }
        else
        {
            await using var readings = new NpgsqlCommand("""
                INSERT INTO qms.readings(event_id,channel,metric,sample_no,value_text,unit)
                SELECT event_id, (item->>'channel')::numeric::smallint, item->>'metric',
                       (item->>'sampleNo')::numeric::int, item->>'value',item->>'unit'
                FROM qms.events, jsonb_array_elements(payload->'channels') item
                WHERE event_id=$1
                """, connection, transaction);
            readings.Parameters.AddWithValue(id);
            if (await readings.ExecuteNonQueryAsync(ct) != 8)
                throw new InvalidDataException("Incomplete test");
        }
        await transaction.CommitAsync(ct);
    }
}
