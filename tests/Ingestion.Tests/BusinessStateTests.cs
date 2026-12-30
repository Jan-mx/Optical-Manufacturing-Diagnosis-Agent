using System.Text.Json.Nodes;
using Xunit;
using static Optical.Manufacturing.Diagnosis.Ingestion.EventDecision;

namespace Optical.Manufacturing.Diagnosis.Ingestion.Tests;

public class BusinessStateTests
{
    private static JsonObject Sample(string name) =>
        JsonNode.Parse(File.ReadAllText(Path.Combine(ContractExamplesTests.Examples,
            "valid", name + ".json")))!.AsObject();

    private readonly JsonObject initial = Sample("initial");
    private readonly JsonObject retest = Sample("retest");
    private readonly JsonObject fork = Sample("offline-fork");

    [Fact]
    public void IdempotencyUsesContentBeforeVersionChecks()
    {
        var reordered = new JsonObject(initial.Reverse().Select(pair =>
            KeyValuePair.Create(pair.Key, pair.Value?.DeepClone())));
        Assert.Equal(Retry, EventPolicy.Decide(reordered, [new(initial, 1), new(retest, 2)]));
        Assert.Equal(IdConflict, EventPolicy.Decide(Sample("id-collision"), [new(initial, 1)]));
        retest["eventId"] = initial["eventId"]!.DeepClone();
        Assert.Equal(IdConflict, EventPolicy.Decide(retest, [new(initial, 1)]));
    }

    [Fact]
    public void RetestNeedsMatchingPredecessorAndServerVersion()
    {
        Assert.Equal(Accept, EventPolicy.Decide(initial, []));
        Assert.Equal(MissingPredecessor, EventPolicy.Decide(retest, []));
        Assert.Equal(Accept, EventPolicy.Decide(retest, [new(initial, 1)]));
        retest["baseVersion"] = 2;
        Assert.Equal(VersionConflict, EventPolicy.Decide(retest, [new(initial, 1)]));
        retest["previousEventId"] = null;
        Assert.Equal(MissingPredecessor, EventPolicy.Decide(retest, [new(initial, 1)]));
    }

    [Fact]
    public void EitherSiblingRequiresReviewAndBlocksFurtherUpdates()
    {
        Assert.Equal(BranchConflict, EventPolicy.Decide(fork, [new(initial, 1), new(retest, 2)]));
        Assert.Equal(BranchConflict, EventPolicy.Decide(retest, [new(initial, 1), new(fork, 2)]));
        var next = Sample("retest");
        next["eventId"] = "05fc9be7-6e7a-4c1b-b578-71eb8a89b8cb";
        next["previousEventId"] = retest["eventId"]!.DeepClone();
        next["baseVersion"] = 2;
        Assert.Equal(BranchConflict, EventPolicy.Decide(next,
            [new(initial, 1), new(retest, 2), new(fork, null)]));
    }

    [Fact]
    public void SimultaneousFirstTestsCannotOverwriteEachOther()
    {
        fork["baseVersion"] = 0;
        fork["previousEventId"] = null;
        fork["attemptNo"] = 1;
        Assert.Equal(BranchConflict, EventPolicy.Decide(fork, [new(initial, 1)]));
        fork["routeVisit"] = 2;
        Assert.Equal(Accept, EventPolicy.Decide(fork, [new(initial, 1)]));
    }

    [Theory]
    [InlineData("factoryId")]
    [InlineData("workOrderId")]
    [InlineData("productSN")]
    [InlineData("processCode")]
    [InlineData("routeVisit")]
    public void PredecessorsCannotCrossResultKeys(string field)
    {
        retest[field] = field == "routeVisit" ? JsonValue.Create(2) : JsonValue.Create("OTHER");
        Assert.Equal(VersionConflict, EventPolicy.Decide(retest, [new(initial, 1)]));
    }
}
