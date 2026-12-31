extern alias delivery;
using Xunit;
using static delivery::Omda.Delivery.MesPolicy;

namespace Optical.Manufacturing.Diagnosis.Ingestion.Tests;

public class MesPolicyTests
{
    private readonly Fact initial = new(Guid.NewGuid(), null, 0, 1, "FAIL");
    private static Fact Child(Fact parent, string result = "PASS") =>
        new(Guid.NewGuid(), parent.Id, parent.Basis + 1, parent.Attempt + 1, result);

    [Fact]
    public void LateRootResolvesWholeChain()
    {
        var second = Child(initial, "FAIL");
        var third = Child(second);
        Assert.All(Resolve([third, second]).Values, d => Assert.Equal("pending", d.Status));
        var resolved = Resolve([third, second, initial]);
        Assert.Equal(new Decision("effective", 3), resolved[third.Id]);
        Assert.Equal(new Decision("history", 2), resolved[second.Id]);
        Assert.Equal(new Decision("history", 1), resolved[initial.Id]);
    }

    [Fact]
    public void SiblingsAndTheirDescendantsNeverWinByArrivalOrder()
    {
        var a = Child(initial, "FAIL");
        var b = Child(initial);
        var next = Child(a);
        foreach (var state in new[] { Resolve([initial, a, next, b]), Resolve([b, a, next, initial]) })
        {
            Assert.Equal(new Decision("disputed"), state[a.Id]);
            Assert.Equal(new Decision("disputed"), state[b.Id]);
            Assert.Equal(new Decision("review"), state[next.Id]);
            Assert.DoesNotContain(state.Values, row => row.Status == "effective");
        }
    }

    [Theory]
    [InlineData("PASS", "FAIL", 1)]
    [InlineData("FAIL", "PENDING", 1)]
    [InlineData("FAIL", "PASS", 0)]
    [InlineData("FAIL", "PASS", 2)]
    public void UnauthorizedUncertainOrStaleRetestsCannotAdvance(string prior, string result, long basis)
    {
        var root = initial with { Result = prior };
        var child = Child(root, result) with { Basis = basis };
        var state = Resolve([root, child]);
        Assert.Equal(new Decision("effective", 1), state[root.Id]);
        Assert.Equal(new Decision("review"), state[child.Id]);
    }

    [Fact]
    public void SimultaneousRootsFreezeTheVisit()
    {
        var other = initial with { Id = Guid.NewGuid() };
        Assert.All(Resolve([initial, other]).Values, d => Assert.Equal("disputed", d.Status));
    }

    [Fact]
    public void UnknownStandardDoesNotAuthorizeProduction()
    {
        Assert.Equal("review", Resolve([initial with { Result = "PENDING" }])[initial.Id].Status);
    }
}
