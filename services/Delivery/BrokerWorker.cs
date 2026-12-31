using System.Text;
using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using RabbitMQ.Client;

namespace Omda.Delivery;

public sealed class BrokerWorker(NpgsqlDataSource db, IConfiguration config, ILogger<BrokerWorker> logger)
    : BackgroundService
{
    private volatile bool connected;
    public bool Connected => connected;

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var role = config["ROLE"]!;
        var publisher = role == "publisher";
        var factory = new ConnectionFactory
        {
            Uri = new Uri(config["AMQP_URI"]!),
            AutomaticRecoveryEnabled = false,
            RequestedHeartbeat = TimeSpan.FromSeconds(10)
        };
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await using var connection = await factory.CreateConnectionAsync(stoppingToken);
                var options = new CreateChannelOptions(publisherConfirmationsEnabled: publisher,
                    publisherConfirmationTrackingEnabled: publisher);
                await using var channel = await connection.CreateChannelAsync(options, stoppingToken);
                connected = true;
                while (channel.IsOpen && !stoppingToken.IsCancellationRequested)
                {
                    var worked = publisher ? await PublishNext(channel, stoppingToken)
                        : await ConsumeNext(channel, role, stoppingToken);
                    if (!worked) await Task.Delay(200, stoppingToken);
                }
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { return; }
            catch (Exception ex)
            {
                logger.LogWarning("Delivery loop restarting after {Type}", ex.GetType().Name);
            }
            finally { connected = false; }
            await Task.Delay(TimeSpan.FromSeconds(2), stoppingToken);
        }
    }

    private async Task<bool> PublishNext(IChannel channel, CancellationToken ct)
    {
        await using var connection = await db.OpenConnectionAsync(ct);
        await using var tx = await connection.BeginTransactionAsync(ct);
        await using var select = new NpgsqlCommand("""
            SELECT o.event_id, o.destination, e.payload::text
            FROM intake.outbox o JOIN intake.events e USING(event_id)
            WHERE o.published_at IS NULL AND o.attempts < 5 AND o.next_at <= now()
            ORDER BY o.next_at, o.event_id, o.destination
            LIMIT 1 FOR UPDATE OF o SKIP LOCKED
            """, connection, tx);
        Guid id;
        string destination;
        byte[] body;
        await using (var reader = await select.ExecuteReaderAsync(ct))
        {
            if (!await reader.ReadAsync(ct)) return false;
            id = reader.GetGuid(0);
            destination = reader.GetString(1);
            body = Encoding.UTF8.GetBytes(reader.GetString(2));
        }

        string? failure = null;
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
            timeout.CancelAfter(TimeSpan.FromSeconds(8));
            var properties = new BasicProperties
            {
                MessageId = id.ToString(), ContentType = "application/json", Persistent = true
            };
            // Mandatory returns and negative confirmations fail this await.
            await channel.BasicPublishAsync("omda.events", destination, true, properties, body, timeout.Token);
        }
        catch (Exception ex) when (!ct.IsCancellationRequested)
        {
            failure = ex.GetType().Name;
            logger.LogWarning("Publish {Id} to {Destination} failed: {Type}", id, destination, failure);
        }

        await using var update = new NpgsqlCommand("""
            WITH task AS (
                UPDATE intake.outbox SET attempts=attempts+1,last_error=$3,
                    next_at=clock_timestamp() + (1 << attempts) * interval '1 second',
                    published_at=CASE WHEN $3 IS NULL THEN clock_timestamp() END
                WHERE event_id=$1 AND destination=$2
                RETURNING event_id,destination
            ) INSERT INTO intake.deliveries(event_id,destination,outcome)
              SELECT event_id,destination,CASE WHEN $3 IS NULL THEN 'published' ELSE 'failed' END FROM task
            """, connection, tx);
        update.Parameters.AddWithValue(id);
        update.Parameters.AddWithValue(destination);
        update.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)failure ?? DBNull.Value);
        await update.ExecuteNonQueryAsync(ct);
        await tx.CommitAsync(ct);
        return true;
    }

    private async Task<bool> ConsumeNext(IChannel channel, string role, CancellationToken ct)
    {
        // A single outstanding, unacknowledged message per simulation consumer.
        var message = await channel.BasicGetAsync("omda." + role, autoAck: false, cancellationToken: ct);
        if (message is null) return false;
        // Only the isolated simulator can mount controls, never a station request.
        if (role == "mes" && config["SIM_CONTROLS"] is string folder &&
            Guid.TryParse(message.BasicProperties.MessageId, out var id))
        {
            var key = Path.Combine(folder, id.ToString());
            if (File.Exists(key + ".reject") || File.Exists(key + ".hold"))
            {
                using var payload = JsonDocument.Parse(message.Body);
                if (payload.RootElement.GetProperty("workOrderId").GetString()?.StartsWith("WO-EVAL-", StringComparison.Ordinal) == true)
                {
                    if (File.Exists(key + ".reject"))
                    {
                        await channel.BasicNackAsync(message.DeliveryTag, false, false, ct);
                        await File.WriteAllTextAsync($"/receipts/{id}.rejected", DateTime.UtcNow.ToString("O"), ct);
                        return true;
                    }
                    var until = DateTime.UtcNow.AddSeconds(25);
                    while (File.Exists(key + ".hold") && DateTime.UtcNow < until)
                        await Task.Delay(100, ct);
                }
            }
        }
        var committed = false;
        for (var attempt = 1; attempt <= 3; attempt++)
        {
            try
            {
                using var document = JsonDocument.Parse(message.Body);
                await Handler.ApplyAsync(db, document.RootElement, ct);
                committed = true;
                break;
            }
            catch (Exception ex) when (!ct.IsCancellationRequested)
            {
                logger.LogWarning("{Role} attempt {Attempt} failed: {Type}", role, attempt, ex.GetType().Name);
                if (ex is JsonException or InvalidDataException || attempt == 3) break;
                await Task.Delay(TimeSpan.FromSeconds(attempt), ct);
            }
        }
        if (committed) await channel.BasicAckAsync(message.DeliveryTag, false, ct);
        else await channel.BasicNackAsync(message.DeliveryTag, false, false, ct);
        return true;
    }
}
