using System.Diagnostics;
using System.Text.Json;
using Omda.StationCore;

internal static class Program
{
    public static int Main(string[] args)
    {
        var count = 10000;
        for (var index = 0; index < args.Length - 1; index++)
        {
            if (args[index] == "--count")
            {
                count = int.Parse(args[index + 1], System.Globalization.CultureInfo.InvariantCulture);
            }
        }

        if (count < 10000)
        {
            Console.Error.WriteLine("Scale validation requires at least 10000 events.");
            return 2;
        }

        var root = Path.Combine(Path.GetTempPath(), "omda-station-scale", Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(root);
            var queue = new StationQueue(Path.Combine(root, "station.db"));
            var devices = new[] { "SIM-01", "SIM-02", "SIM-03" };
            var sequences = new Dictionary<string, int>();
            var stopwatch = Stopwatch.StartNew();

            for (var index = 0; index < count; index++)
            {
                var device = devices[index % devices.Length];
                sequences[device] = sequences.TryGetValue(device, out var sequence) ? sequence + 1 : 1;
                var simulation = Simulator.Run(new SimulationOptions(
                    device,
                    $"WO-SCALE-{device}",
                    $"SN-SCALE-{device}-{index + 1:D6}",
                    PreviousEventId: null,
                    BaseVersion: 0,
                    AttemptNo: 1,
                    Offline: true,
                    Sequence: sequences[device],
                    Mode: SimulationMode.Normal));
                queue.Enqueue(JsonSerializer.SerializeToElement(simulation.Event), simulation.RuleSnapshot);

                if ((index + 1) % 1000 == 0 || index + 1 == count)
                {
                    Console.WriteLine($"Generated {index + 1}/{count} events.");
                }
            }

            stopwatch.Stop();
            var rows = queue.List();
            Validate(rows, count, devices);
            Console.WriteLine(
                $"Station scale passed: {rows.Count} unique events, " +
                $"{devices.Length} devices, 8 channels per event, {stopwatch.ElapsedMilliseconds} ms.");
            return 0;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine($"Station scale failed: {exception.Message}");
            return 1;
        }
        finally
        {
            try
            {
                Directory.Delete(root, recursive: true);
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
            {
            }
        }
    }

    private static void Validate(IReadOnlyList<QueueRow> rows, int expectedCount, string[] devices)
    {
        if (rows.Count != expectedCount)
        {
            throw new InvalidOperationException($"Expected {expectedCount} queue rows, found {rows.Count}.");
        }

        if (rows.Select(row => row.EventId).Distinct().Count() != expectedCount)
        {
            throw new InvalidOperationException("Event IDs are not unique.");
        }

        if (rows.Select(row => row.Payload.GetProperty("deviceId").GetString()).Distinct().Count() < devices.Length)
        {
            throw new InvalidOperationException("Validation must cover at least three devices.");
        }

        if (rows.Any(row => row.State != "pending" || row.Attempts != 0))
        {
            throw new InvalidOperationException("All generated events must remain pending before upload.");
        }

        foreach (var row in rows)
        {
            var channels = row.Payload.GetProperty("channels").EnumerateArray()
                .Select(channel => channel.GetProperty("channel").GetInt32())
                .ToArray();
            if (!channels.SequenceEqual([1, 2, 3, 4, 5, 6, 7, 8]))
            {
                throw new InvalidOperationException($"Event {row.EventId} does not contain channels 1-8 once each.");
            }
        }
    }
}
