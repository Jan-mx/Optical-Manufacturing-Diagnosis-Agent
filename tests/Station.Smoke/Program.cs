using System.IO;
using System.Windows;
using Microsoft.Data.Sqlite;
using Omda.StationCore;
using Optical.Manufacturing.Diagnosis.Station;

internal static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        var path = Path.Combine(Path.GetTempPath(), $"omda-{Guid.NewGuid():N}.db");
        var live = args.Contains("--integrated");
        Environment.SetEnvironmentVariable("OMDA_OFFLINE", "1");
        try
        {
            var first = new MainViewModel("SIM-01", path) { Mode = (int)SimulationMode.MissingChannel };
            var window = new MainWindow(first);
            window.Measure(new Size(1260, 850));
            window.Arrange(new Rect(0, 0, 1260, 850));
            first.CycleInstrumentCommand.Execute(null);
            first.RunTestCommand.Execute(null);
            Check(first.InstrumentState == "disconnected" && first.Queue.Count == 0, "instrument disconnected");
            first.CycleInstrumentCommand.Execute(null);
            first.RunTestCommand.Execute(null);
            Check(first.InstrumentState == "timeout" && first.Queue.Count == 0, "instrument timeout");
            first.CycleInstrumentCommand.Execute(null);
            first.RunTestCommand.Execute(null);
            Check(first.Queue.Count == 0, "incomplete channels must not upload");
            first.Mode = (int)SimulationMode.HighLoss;
            first.RunTestCommand.Execute(null);
            Check(first.CurrentReadings.Length == 8 && first.CurrentResult == "FAIL", "initial FAIL");
            var parent = first.CurrentEventId;
            window.Close();

            var second = new MainViewModel("SIM-01", path);
            Check(second.CurrentEventId == parent && second.Queue.Single().State == "pending", "offline restart");
            second.StartRetestCommand.Execute(null);
            Check(second.CurrentResult == "PASS" && second.CurrentEventId != parent, "retest PASS");
            var child = second.SelectedHistoryItem!;
            Check(child.PreviousEventId == parent && child.BaseVersion == 1 && child.LocalSequence == 2, "lineage");
            Check(second.Queue.Count == 2, "two durable events");
            second.HistorySearchSN = child.ProductSN;
            second.SearchHistoryCommand.Execute(null);
            Check(second.History.Count == 2, "SN history includes retest");
            if (live)
            {
                second.ToggleNetworkCommand.Execute(null);
                var timeout = DateTime.UtcNow.AddSeconds(30);
                while (second.Queue.Any(r => r.State != "accepted") && DateTime.UtcNow < timeout)
                {
                    app.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.Background);
                    Thread.Sleep(50);
                }
                Check(second.Queue.All(r => r.State == "accepted"), "automatic upload");
                Console.WriteLine($"Retest {child.EventId}");
            }
            second.Stop();
            Console.WriteLine("Station smoke passed.");
        }
        finally
        {
            app.Shutdown();
            SqliteConnection.ClearAllPools();
            foreach (var suffix in new[] { "", "-wal", "-shm", "-journal" }) File.Delete(path + suffix);
        }
    }

    private static void Check(bool condition, string name)
    {
        if (!condition) throw new InvalidOperationException($"Station check failed: {name}");
    }
}
