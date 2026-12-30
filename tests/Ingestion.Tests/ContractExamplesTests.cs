using System.Text.Json;
using Omda.Contracts;
using Xunit;

namespace Optical.Manufacturing.Diagnosis.Ingestion.Tests;

public class ContractExamplesTests
{
    // Read the same source files as pytest and Vitest, never stale bin copies.
    internal static readonly string Examples = Path.Combine(
        Path.GetDirectoryName(typeof(ContractExamplesTests).Assembly.Location)!,
        "..", "..", "..", "..", "..", "contracts", "examples");

    [Theory]
    [InlineData("valid", true)]
    [InlineData("invalid", false)]
    public void MatchesSharedFixtures(string directory, bool expected)
    {
        var files = Directory.GetFiles(Path.Combine(Examples, directory), "*.json");
        Assert.NotEmpty(files);
        foreach (var file in files)
        {
            using var document = JsonDocument.Parse(File.ReadAllText(file));
            Assert.True(EventSchema.Matches(document.RootElement) == expected, file);
        }
    }
}
