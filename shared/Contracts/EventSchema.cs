using System.Text.Json;
using Json.Schema;

namespace Omda.Contracts;

public static class EventSchema
{
    private static readonly JsonSchema Schema = JsonSchema.FromText(
        File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "contracts", "test-event.v1.schema.json")));

    public static bool Matches(JsonElement payload) =>
        Schema.Evaluate(payload, new EvaluationOptions
        {
            RequireFormatValidation = true,
            OutputFormat = OutputFormat.Flag
        }).IsValid;
}
