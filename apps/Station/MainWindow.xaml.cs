using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using System.Net.Http;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Omda.Contracts;
using Omda.StationCore;

namespace Optical.Manufacturing.Diagnosis.Station;

public partial class MainWindow : Window
{
    public MainWindow(MainViewModel viewModel)
    {
        InitializeComponent();
        DataContext = viewModel;
        Closed += (_, _) => viewModel.Stop();
    }

    public MainWindow()
    {
        InitializeComponent();
        var device = Environment.GetEnvironmentVariable("OMDA_DEVICE") ?? "SIM-01";
        if (device is not ("SIM-01" or "SIM-02" or "SIM-03")) throw new InvalidOperationException("未知模拟设备");
        var guard = new Mutex(true, $"Local\\OMDA-{device}", out var acquired);
        if (!acquired)
        {
            MessageBox.Show($"工位 {device} 已运行。");
            guard.Dispose();
            Application.Current.Shutdown();
            return;
        }
        var vm = new MainViewModel(device);
        DataContext = vm;
        Closed += (_, _) => { vm.Stop(); guard.ReleaseMutex(); guard.Dispose(); };
    }
}

public sealed partial class MainViewModel : ObservableObject
{
    private readonly StationQueue store;
    private readonly HttpClient client = new(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false })
    {
        BaseAddress = new Uri("http://127.0.0.1:5180/"), Timeout = TimeSpan.FromSeconds(6)
    };
    private readonly CancellationTokenSource shutdown = new();
    private CancellationTokenSource batchCancellation = new();
    private readonly string? token = Environment.GetEnvironmentVariable("OMDA_TOKEN");
    private string instrumentState = "connected";
    private int localSequence;
    public string DeviceId { get; }
    public ObservableCollection<TestEvent> History { get; } = [];
    public ObservableCollection<LogEntry> Logs { get; } = [];
    public sealed record LogEntry(DateTime Time, string Message);
    [ObservableProperty] private string workOrderId = "WO-101";
    [ObservableProperty] private string productSN = $"DEMO-{Guid.NewGuid():N}"[..13];
    [ObservableProperty] private string manualPreviousEventId = "";
    [ObservableProperty] private string manualBaseVersion = "";
    [ObservableProperty] private TestEvent? selectedHistoryItem;
    [ObservableProperty] private QueueRow? selectedQueueItem;
    [ObservableProperty] private IReadOnlyList<QueueRow> queue = [];
    [ObservableProperty] private object[] queueStates = [];
    [ObservableProperty] private object[] currentReadings = [];
    [ObservableProperty] private int mode;
    [ObservableProperty] private bool offline;
    [ObservableProperty] private bool isGenerating;
    [ObservableProperty] private int batchProgressValue;
    [ObservableProperty] private string batchCount = "200";
    [ObservableProperty] private string batchFailRate = "0.1";
    [ObservableProperty] private string batchWorkOrderPrefix = "WO-BATCH";
    [ObservableProperty] private string historySearchSN = "";
    [ObservableProperty] private string historySearchOrder = "";
    public string NetworkState => Offline ? "离线" : "允许上传";
    public Brush NetworkBrush => Offline ? Brushes.Firebrick : Brushes.SeaGreen;
    public string NetworkAction => Offline ? "恢复联网" : "模拟断网";
    public string RetestNotice => "选择同工单、同 SN 的历史记录，或填写前序 UUID 和基础版本。";
    public string CurrentResult => SelectedHistoryItem?.TestResult ?? "待测";
    public Brush ResultBrush => CurrentResult switch
    {
        "PASS" => Brushes.SeaGreen, "FAIL" => Brushes.Firebrick, _ => Brushes.DarkGoldenrod
    };
    public Guid? CurrentEventId => SelectedHistoryItem?.EventId;
    public DateTime? CurrentTime => SelectedHistoryItem?.TestTime.ToLocalTime();

    public MainViewModel(string device, string? simulationDb = null)
    {
        DeviceId = device;
        var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "OMDA", "Station", device, "station.db");
        store = new StationQueue(simulationDb ?? path);
        Refresh();
        foreach (var row in Queue) History.Add(row.Payload.Deserialize<TestEvent>()!);
        localSequence = History.Select(e => e.LocalSequence).DefaultIfEmpty().Max();
        SelectedHistoryItem = History.FirstOrDefault();
        Offline = Environment.GetEnvironmentVariable("OMDA_OFFLINE") == "1" || string.IsNullOrEmpty(token);
        if (string.IsNullOrEmpty(token)) Log("未配置工位凭据，仅保存本地测试。");
        _ = UploadLoopAsync(shutdown.Token);
    }

    partial void OnSelectedHistoryItemChanged(TestEvent? value)
    {
        if (value is null) return;
        WorkOrderId = value.WorkOrderId;
        ProductSN = value.ProductSN;
        CurrentReadings = value.Channels.Select(c =>
        {
            var limit = SimulationRule.ChannelThreshold(c.Channel);
            var reading = double.Parse(c.Value, System.Globalization.CultureInfo.InvariantCulture);
            var unknown = value.TestResult == "PENDING";
            return new { Label = $"通道 {c.Channel}", ValueText = c.Value,
                ThresholdText = unknown ? "标准待确认" : $"{limit.Low:F2} – {limit.High:F2} {limit.Unit}",
                Background = unknown ? "#FBF4DC" : reading >= limit.Low && reading <= limit.High ? "#E7F1E7" : "#F8E3E0" };
        }).ToArray();
        foreach (var name in new[] { nameof(CurrentResult), nameof(CurrentEventId), nameof(CurrentTime), nameof(ResultBrush) })
            OnPropertyChanged(name);
    }

    [RelayCommand] private void RunTest()
    {
        if (instrumentState != "connected") { Log("仪器状态异常，拒绝本次测量。"); return; }
        Measure(null, 0, 1);
    }

    public string InstrumentState
    {
        get => instrumentState;
        set
        {
            if (SetProperty(ref instrumentState, value))
            {
                OnPropertyChanged(nameof(InstrumentStateText));
                OnPropertyChanged(nameof(InstrumentStateBrush));
            }
        }
    }

    public string InstrumentStateText => instrumentState switch
    {
        "connected" => "已连接",
        "disconnected" => "已断开",
        _ => "超时"
    };

    public Brush InstrumentStateBrush => instrumentState switch
    {
        "connected" => Brushes.SeaGreen,
        "disconnected" => Brushes.Firebrick,
        _ => Brushes.DarkGoldenrod
    };

    [RelayCommand] private void CycleInstrument() => InstrumentState = instrumentState switch
    {
        "connected" => "disconnected",
        "disconnected" => "timeout",
        _ => "connected"
    };

    [RelayCommand]
    private async Task GenerateBatchAsync()
    {
        if (IsGenerating) return;
        if (InstrumentState != "connected") { Log("仪器状态异常，无法开始批量测量。"); return; }
        if (!int.TryParse(BatchCount, out var count) || count is < 1 or > 5000
            || !double.TryParse(BatchFailRate, NumberStyles.Float, CultureInfo.InvariantCulture, out var failRate)
            || !double.IsFinite(failRate) || failRate is < 0 or > 1)
        {
            Log("数量需为 1–5000，失败率需为 0–1。");
            return;
        }

        IsGenerating = true;
        BatchProgressValue = 0;
        batchCancellation.Dispose();
        batchCancellation = CancellationTokenSource.CreateLinkedTokenSource(shutdown.Token);
        var progress = new Progress<int>(value => BatchProgressValue = value);
        var prefix = string.IsNullOrWhiteSpace(BatchWorkOrderPrefix) ? "WO-101" : BatchWorkOrderPrefix.Trim();
        try
        {
            var offline = Offline;
            var batch = Guid.NewGuid().ToString("N")[..8];
            await Task.Run(() =>
            {
                for (var completed = 0; completed < count; completed++)
                {
                    batchCancellation.Token.ThrowIfCancellationRequested();
                    var sequence = Interlocked.Increment(ref localSequence);
                    var order = count <= 500 ? prefix : $"{prefix}-{batch}-{completed/500+1:D2}";
                    var simulation = Simulator.Run(new SimulationOptions(
                        DeviceId, order, $"SN-{batch}-{completed + 1:D5}", null, 0, 1,
                        offline, sequence,
                        failRate > 0 && Random.Shared.NextDouble() < failRate
                            ? SimulationMode.HighLoss
                            : SimulationMode.Normal));

                    store.Enqueue(JsonSerializer.SerializeToElement(simulation.Event), simulation.RuleSnapshot);
                    if ((completed + 1) % 200 == 0 || completed + 1 == count)
                    {
                        ((IProgress<int>)progress).Report(completed + 1);
                    }
                }
            }, batchCancellation.Token);

            Log($"批量生成 {count} 条完成。");
            Refresh();
        }
        catch (OperationCanceledException)
        {
            Log($"批量生成已取消 · 已生成 {BatchProgressValue} 条。");
            Refresh();
        }
        catch (Exception e)
        {
            Log($"批量生成失败 · {e.GetType().Name}");
            Refresh();
        }
        finally
        {
            IsGenerating = false;
            History.Clear();
            foreach (var row in Queue.Take(200)) History.Add(row.Payload.Deserialize<TestEvent>()!);
        }
    }

    [RelayCommand] private void CancelBatch() => batchCancellation.Cancel();

    [RelayCommand]
    private void SearchHistory()
    {
        try
        {
            var rows = store.SearchHistory(HistorySearchSN, HistorySearchOrder, 200);
            History.Clear();
            foreach (var row in rows.Reverse()) History.Insert(0, row.Payload.Deserialize<TestEvent>()!);
            Log($"历史查询完成 · {rows.Count} 条。");
        }
        catch (ArgumentException) { Log("请输入产品 SN 或工单号。"); }
        catch (Exception e) { Log($"历史查询失败 · {e.GetType().Name}"); }
    }

    [RelayCommand]
    private void StartRetest()
    {
        if (!string.IsNullOrWhiteSpace(ManualPreviousEventId))
        {
            if (!Guid.TryParse(ManualPreviousEventId, out var id) || !int.TryParse(ManualBaseVersion, out var v)
                || v < 1 || v == int.MaxValue) { Log("需要有效的前序 UUID 和正整数基础版本。"); return; }
            Measure(id, v, v + 1);
        }
        else if (SelectedHistoryItem is { } item && item.WorkOrderId == WorkOrderId && item.ProductSN == ProductSN)
            Measure(item.EventId, item.BaseVersion + 1, item.AttemptNo + 1);
        else Log("请先选择同工单和同 SN 的历史记录。");
    }

    private void Measure(Guid? previous, int basis, int attempt)
    {
        try
        {
            if (IsGenerating || InstrumentState != "connected") { Log("请等待批量结束并确认仪器已连接。"); return; }
            var test = Simulator.Run(new(DeviceId, WorkOrderId.Trim(), ProductSN.Trim(), previous, basis,
                attempt, Offline, checked(localSequence + 1), (SimulationMode)Mode));
            store.Enqueue(JsonSerializer.SerializeToElement(test.Event), test.RuleSnapshot);
            localSequence = test.Event.LocalSequence;
            History.Insert(0, test.Event);
            SelectedHistoryItem = test.Event;
            Refresh();
            Log($"{test.Event.ProductSN} · {test.Event.TestResult} · 已在本地保存");
        }
        catch (InvalidDataException e) { Log(e.Message); }
        catch (ArgumentException) { Log("事件未通过校验，请检查工单、SN 和前序。"); }
        catch (Exception e) { Log($"本地保存失败 · {e.GetType().Name}"); }
    }

    [RelayCommand]
    private void ToggleNetwork()
    {
        if (string.IsNullOrEmpty(token)) { Log("请使用启动脚本配置凭据。"); return; }
        Offline = !Offline;
        OnPropertyChanged(nameof(NetworkState));
        OnPropertyChanged(nameof(NetworkBrush));
        OnPropertyChanged(nameof(NetworkAction));
    }

    [RelayCommand]
    private void RetrySelected()
    {
        if (SelectedQueueItem is not { State: "blocked" or "pending" } row) return;
        try { store.Retry(row.EventId); Refresh(); Log("已安排重试，保留原事件 ID。"); }
        catch (InvalidOperationException) { Refresh(); Log("队列状态已变化。"); }
    }

    private void Refresh()
    {
        var selected = SelectedQueueItem?.EventId;
        Queue = store.List().Reverse().ToArray();
        SelectedQueueItem = Queue.FirstOrDefault(q => q.EventId == selected);
        QueueStates = Queue.GroupBy(r => r.State).Select(g => new
        {
            Label = (g.Key switch { "accepted" => "已接收", "pending" => "待上传", "uploading" => "上传中", _ => "需处理" }) + $" {g.Count()}",
            Surface = g.Key switch { "accepted" => "#E7F1E7", "blocked" => "#F8E3E0", _ => "#FBF4DC" }
        }).ToArray();
    }

    private void Log(string message)
    {
        Logs.Insert(0, new(DateTime.Now, message));
        if (Logs.Count > 200) Logs.RemoveAt(Logs.Count - 1);
        store.AppendLog(DeviceId, "info", message, token);
    }

    private async Task UploadLoopAsync(CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        try
        {
            while (await timer.WaitForNextTickAsync(ct))
            {
                if (Offline || string.IsNullOrEmpty(token) || !Queue.Any(q => q.State == "pending")) continue;
                try
                {
                    var before = Queue.ToDictionary(q => q.EventId);
                    if (!await Task.Run(() => store.UploadNextAsync(client, token, ct), ct)) continue;
                    Refresh();
                    foreach (var row in Queue.Where(q => before.TryGetValue(q.EventId, out var old) &&
                        (q.Attempts != old.Attempts || q.State != old.State)))
                        Log($"{row.ProductSN} · {(row.State == "accepted" ? "接入已确认" : row.State)} · 第 {row.Attempts} 次");
                }
                catch (Exception e) when (!ct.IsCancellationRequested) { Log($"上传任务异常 · {e.GetType().Name}"); }
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
    }

    public void Stop()
    {
        shutdown.Cancel();
        batchCancellation.Cancel();
        client.Dispose();
    }
}
