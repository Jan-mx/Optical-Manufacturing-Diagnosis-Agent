using System.Text.Json;
using System.Text.Json.Nodes;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

public enum EventDecision
{
    Accept, Retry, IdConflict, MissingPredecessor, VersionConflict, BranchConflict
}

// A null server version represents a retained, disputed branch.
public sealed record RecordedEvent(JsonObject Payload, long? ServerVersion);

public static class EventPolicy
{
    private static readonly string[] Key = ["factoryId", "workOrderId", "productSN", "processCode", "routeVisit"];

    // Both the candidate and the snapshot must already have passed schema validation.
    // No mutation or persistence here. A writer must recheck the version atomically.
    public static EventDecision Decide(JsonObject candidate, IReadOnlyList<RecordedEvent> history)
    {
        bool SameKey(RecordedEvent row) =>
            Key.All(field => JsonNode.DeepEquals(candidate[field], row.Payload[field]));

        var existing = history.FirstOrDefault(row =>
            JsonNode.DeepEquals(row.Payload["eventId"], candidate["eventId"]));
        if (existing is not null)
            return JsonNode.DeepEquals(candidate, existing.Payload)
                ? EventDecision.Retry : EventDecision.IdConflict;

        var group = history.Where(SameKey).ToArray();
        if (group.Any(row => row.ServerVersion is null))
            return EventDecision.BranchConflict;

        var previous = candidate["previousEventId"];
        var basis = candidate["baseVersion"].Deserialize<decimal>();
        if (previous is null)
        {
            if (basis != 0 || candidate["attemptNo"].Deserialize<decimal>() != 1)
                return EventDecision.MissingPredecessor;
            return group.Length == 0 ? EventDecision.Accept : EventDecision.BranchConflict;
        }

        var parent = history.FirstOrDefault(row => JsonNode.DeepEquals(row.Payload["eventId"], previous));
        if (parent is null)
            return EventDecision.MissingPredecessor;
        if (!SameKey(parent) || parent.ServerVersion != basis)
            return EventDecision.VersionConflict;

        if (group.Any(row => JsonNode.DeepEquals(row.Payload["previousEventId"], previous)))
            return EventDecision.BranchConflict;
        return group.Max(row => row.ServerVersion) == basis
            ? EventDecision.Accept : EventDecision.VersionConflict;
    }
}
