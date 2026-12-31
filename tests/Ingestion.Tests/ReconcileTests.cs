using Xunit;

namespace Optical.Manufacturing.Diagnosis.Ingestion.Tests;

public class ReconcileTests
{
    private static readonly DateTime AsOf = new(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);

    private static TestFact Test(Guid eventId, string serial, Guid? previous = null, long basis = 0,
        string result = "PASS") =>
        new(eventId, serial, "OP30", 1, previous, basis, result, AsOf, "SIM-01", "R1", []);

    private static MesFact Mes(Guid eventId, string serial, string status = "effective", long? version = 1) =>
        new(eventId, serial, "OP30", 1, status, version);

    private static Snapshot Snapshot(TestFact[] tests, MesFact[]? mes, QueueFact[]? queue = null,
        DateTime? stationAt = null, bool stationComplete = true) =>
        new("WO", AsOf, stationAt ?? AsOf.AddSeconds(-1), stationComplete, tests,
            [], queue ?? [], mes, [], []);

    [Fact]
    public void EqualCountsStillDetectsCurrentEventMismatch()
    {
        var root = Test(Guid.NewGuid(), "SN-A", result: "FAIL");
        var retest = Test(Guid.NewGuid(), "SN-A", root.EventId, 1);
        var wrongCurrent = Mes(root.EventId, "SN-A");

        var actual = Reconcile.Run(Snapshot([root, retest], [wrongCurrent]));

        Assert.Equal(2, actual.Tests);
        Assert.Equal(1, actual.Keys);
        Assert.Equal(1, actual.Retests);
        Assert.Equal(0, actual.Matched);
        Assert.Equal(1, actual.MesEffective);
        Assert.Contains(actual.Findings, finding => finding.Kind == "mismatch" &&
            finding.EventId == retest.EventId && finding.ActualEventId == root.EventId);
    }

    [Fact]
    public void StaleQueueCannotBeReportedAsPending()
    {
        var test = Test(Guid.NewGuid(), "SN-B");
        var queue = new QueueFact(test.EventId, "pending", 0, false);

        var actual = Reconcile.Run(Snapshot([test], [], [queue], AsOf.AddMinutes(-6)));

        Assert.DoesNotContain(actual.Findings, finding => finding.Kind == "pending");
        Assert.Contains(actual.Findings, finding => finding.Kind == "unknown" && finding.EventId == test.EventId);
    }

    [Fact]
    public void FreshPendingQueueWithNoReceiptsReportsPending()
    {
        var test = Test(Guid.NewGuid(), "SN-G");
        var queue = new QueueFact(test.EventId, "pending", 0, false);

        var actual = Reconcile.Run(Snapshot([test], [], [queue]));

        Assert.Contains(actual.Findings, finding => finding.Kind == "pending" &&
            finding.EventId == test.EventId);
    }

    [Fact]
    public void UnavailableMesSourceIsUnknownNotZero()
    {
        var test = Test(Guid.NewGuid(), "SN-H");

        var actual = Reconcile.Run(Snapshot([test], null));

        Assert.Null(actual.Matched);
        Assert.Null(actual.MesEffective);
        Assert.Contains(actual.Findings, finding => finding.Kind == "unknown" &&
            finding.EventId == Guid.Empty);
    }

    [Fact]
    public void TimedOutUploadWithMesEvidenceIsHinted()
    {
        var test = Test(Guid.NewGuid(), "SN-C");
        var queue = new QueueFact(test.EventId, "sent", 1, true);

        var actual = Reconcile.Run(Snapshot([test], [Mes(test.EventId, "SN-C")], [queue]));

        Assert.Equal(1, actual.Matched);
        Assert.Contains(actual.Findings, finding => finding.Kind == "timeout_committed" &&
            finding.EventId == test.EventId);
    }

    [Fact]
    public void BranchConflictDoesNotLetMesSelectAWinner()
    {
        var root = Test(Guid.NewGuid(), "SN-D", result: "FAIL");
        var left = Test(Guid.NewGuid(), "SN-D", root.EventId, 1, "PASS");
        var right = Test(Guid.NewGuid(), "SN-D", root.EventId, 1, "FAIL");

        var actual = Reconcile.Run(Snapshot([root, left, right], [Mes(right.EventId, "SN-D", version: 2)]));

        Assert.Equal(0, actual.Matched);
        Assert.Equal(1, actual.MesEffective);
        Assert.Contains(actual.Findings, finding => finding.Kind == "disputed" && finding.EventId == left.EventId);
        Assert.Contains(actual.Findings, finding => finding.Kind == "disputed" && finding.EventId == right.EventId);
        Assert.DoesNotContain(actual.Findings, finding => finding.Kind == "retest");
    }

    [Fact]
    public void MissingParentAndIdConflictAreExplicit()
    {
        var orphan = Test(Guid.NewGuid(), "SN-E", Guid.NewGuid(), 1);
        var duplicateA = Test(Guid.NewGuid(), "SN-F");
        var duplicateB = duplicateA with { TestResult = "FAIL", Readings = ["1.000"] };

        var actual = Reconcile.Run(Snapshot([orphan, duplicateA, duplicateB], []));

        Assert.Contains(actual.Findings, finding => finding.Kind == "missing_parent" &&
            finding.EventId == orphan.EventId);
        Assert.Contains(actual.Findings, finding => finding.Kind == "id_conflict" &&
            finding.EventId == duplicateA.EventId);
        Assert.Equal(0, actual.Matched);
    }
}
