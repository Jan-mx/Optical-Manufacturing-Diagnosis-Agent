namespace Optical.Manufacturing.Diagnosis.Ingestion;

public static class Reconcile
{
    private static readonly TimeSpan FreshWindow = TimeSpan.FromMinutes(5);

    private sealed record ResultKey(string ProductSN, string ProcessCode, int RouteVisit);

    private sealed record TestNode(TestFact Fact, ResultKey Key, long Version, bool Valid,
        string? InvalidKind = null, Guid? ActualEventId = null);

    public static Comparison Run(Snapshot snapshot)
    {
        var findings = new List<Finding>();
        var warningCodes = new HashSet<string>(StringComparer.Ordinal);
        var warnings = new List<string>();

        void Warn(string code)
        {
            if (warningCodes.Add(code)) warnings.Add(code);
        }

        foreach (var warning in snapshot.Warnings ?? []) Warn(warning);

        var tests = snapshot.Tests ?? [];
        var queueRows = snapshot.Queue ?? [];
        var mesReachable = snapshot.Mes is not null;
        var mesRows = snapshot.Mes ?? [];
        var received = snapshot.Received?.ToHashSet();
        var quality = snapshot.Quality?.ToHashSet();
        var stationFresh = snapshot.StationAt.HasValue &&
            snapshot.StationAt.Value <= snapshot.AsOf &&
            snapshot.AsOf - snapshot.StationAt.Value <= FreshWindow;
        var sourceComplete = stationFresh && snapshot.StationComplete;

        if (!mesReachable) Warn("MES_UNAVAILABLE");
        if (snapshot.Received is null) Warn("RECEIPTS_UNAVAILABLE");
        if (snapshot.Quality is null) Warn("QMS_UNAVAILABLE");
        if (!stationFresh) Warn("STATION_SNAPSHOT_STALE");
        if (!snapshot.StationComplete) Warn("STATION_SNAPSHOT_INCOMPLETE");

        var idConflictIds = new HashSet<Guid>();
        var conflictKeys = new HashSet<ResultKey>();
        var testsById = new Dictionary<Guid, TestFact>();
        foreach (var group in tests.GroupBy(fact => fact.EventId).OrderBy(group => group.Key))
        {
            var rows = group.Distinct().ToArray();
            if (rows.Length == 1)
            {
                testsById[rows[0].EventId] = rows[0];
                continue;
            }

            idConflictIds.Add(group.Key);
            conflictKeys.UnionWith(rows.Select(KeyOf));
            findings.Add(new Finding("id_conflict", "L4", SharedText(rows, row => row.ProductSN),
                group.Key, "相同 EventId 对应多个不同测试载荷。", "隔离冲突事件并核对原始日志。"));
        }

        var mesById = new Dictionary<Guid, MesFact>();
        foreach (var group in mesRows.GroupBy(fact => fact.EventId).OrderBy(group => group.Key))
        {
            var rows = group.Distinct().ToArray();
            if (rows.Length > 1)
            {
                idConflictIds.Add(group.Key);
                if (testsById.TryGetValue(group.Key, out var test)) conflictKeys.Add(KeyOf(test));
                findings.Add(new Finding("id_conflict", "L4", SharedText(rows, row => row.ProductSN),
                    group.Key, "相同 EventId 对应多个不同 MES 载荷。", "隔离冲突记录并核对业务库审计。"));
                continue;
            }

            mesById[group.Key] = rows[0];
        }

        var nodes = new Dictionary<Guid, TestNode>();
        var visiting = new HashSet<Guid>();

        TestNode Visit(Guid eventId)
        {
            if (nodes.TryGetValue(eventId, out var known)) return known;
            var fact = testsById[eventId];
            var key = KeyOf(fact);
            string? invalidKind = null;
            Guid? actual = null;
            long version = 0;

            if (fact.PreviousEventId is not Guid parentId)
            {
                if (fact.BaseVersion != 0)
                {
                    invalidKind = "missing_parent";
                }
                else
                {
                    version = 1;
                }
            }
            else if (!testsById.ContainsKey(parentId))
            {
                invalidKind = "missing_parent";
                actual = parentId;
            }
            else if (!visiting.Add(eventId))
            {
                invalidKind = "review";
            }
            else
            {
                try
                {
                    var parent = Visit(parentId);
                    if (!parent.Valid)
                    {
                        invalidKind = parent.InvalidKind == "missing_parent" ? "missing_parent" : "review";
                        actual = parentId;
                    }
                    else if (!parent.Key.Equals(key))
                    {
                        invalidKind = "missing_parent";
                        actual = parentId;
                    }
                    else if (fact.BaseVersion != parent.Version)
                    {
                        invalidKind = "mismatch";
                        actual = parentId;
                    }
                    else if (!IsFail(parent.Fact.TestResult))
                    {
                        invalidKind = "review";
                        actual = parentId;
                    }
                    else
                    {
                        version = parent.Version + 1;
                    }
                }
                finally
                {
                    visiting.Remove(eventId);
                }
            }

            if (invalidKind is null && !IsKnownResult(fact.TestResult))
                invalidKind = "review";

            var node = new TestNode(fact, key, version, invalidKind is null, invalidKind, actual);
            nodes[eventId] = node;
            return node;
        }

        foreach (var eventId in testsById.Keys.OrderBy(id => id)) Visit(eventId);

        var branchIds = new HashSet<Guid>();
        foreach (var group in nodes.Values.Where(node => node.Fact.PreviousEventId is null && node.Fact.BaseVersion == 0)
                     .GroupBy(node => node.Key).Where(group => group.Count() > 1))
            branchIds.UnionWith(group.Select(node => node.Fact.EventId));
        foreach (var group in nodes.Values.Where(node => node.Fact.PreviousEventId is not null)
                     .GroupBy(node => node.Fact.PreviousEventId!.Value)
                     .Where(group => group.Count() > 1))
            branchIds.UnionWith(group.Select(node => node.Fact.EventId));

        foreach (var eventId in branchIds)
        {
            var node = nodes[eventId];
            nodes[eventId] = node with { Valid = false, InvalidKind = "disputed" };
            findings.Add(new Finding("disputed", "L4", node.Key.ProductSN, eventId,
                "同一前序或同键首测存在并发分支。", "保留双方证据并交授权人员复核。"));
        }

        var blockedKeys = conflictKeys.Union(nodes.Values.Where(node => !node.Valid).Select(node => node.Key)).ToHashSet();
        foreach (var node in nodes.Values.OrderBy(node => node.Fact.EventId))
        {
            if (!node.Valid && node.InvalidKind != "disputed")
            {
                var step = node.InvalidKind switch
                {
                    "missing_parent" => "补齐或澄清前序事件后重检。",
                    "mismatch" => "核对版本链，禁止自动覆盖。",
                    _ => "人工复核状态转换和相关证据。"
                };
                var summary = node.InvalidKind switch
                {
                    "missing_parent" => "复测链引用的前序事件不可用或跨业务键。",
                    "mismatch" => "复测基础版本与前序服务端版本不一致。",
                    _ => "测试状态或复测转换无法确定性判定。"
                };
                findings.Add(new Finding(node.InvalidKind!, node.InvalidKind == "mismatch" ? "L4" : "L1",
                    node.Key.ProductSN, node.Fact.EventId, summary, step, node.ActualEventId));
            }

            if (node.Valid && node.Fact.PreviousEventId is not null)
                findings.Add(new Finding("retest", "L1", node.Key.ProductSN, node.Fact.EventId,
                    "首测不合格，后续已复测。", "查看前序事件，比较两次检测的原始读数。"));
        }

        var latestByKey = nodes.Values.Where(node => node.Valid)
            .GroupBy(node => node.Key)
            .ToDictionary(group => group.Key,
                group => group.OrderByDescending(node => node.Version).ThenBy(node => node.Fact.EventId).First());

        var queueByEvent = queueRows.ToLookup(fact => fact.EventId);
        var matched = 0;
        var mesEffective = mesRows.Count(fact => IsEffective(fact.Status));

        if (!mesReachable)
        {
            findings.Add(new Finding("unknown", "L4", string.Empty, Guid.Empty,
                "MES 证据不可达，无法双向核对。", "恢复 MES 证据源后重跑核对。"));
        }
        else
        {
            foreach (var pair in latestByKey.OrderBy(pair => pair.Key.ProductSN)
                         .ThenBy(pair => pair.Key.ProcessCode).ThenBy(pair => pair.Key.RouteVisit))
            {
                var key = pair.Key;
                var expected = pair.Value;
                if (blockedKeys.Contains(key)) continue;

                var queueRowsForEvent = queueByEvent[expected.Fact.EventId].ToArray();
                if (mesReachable && mesById.ContainsKey(expected.Fact.EventId) &&
                    queueRowsForEvent.Any(row => row.TimedOut))
                {
                    findings.Add(new Finding("timeout_committed", "L1", key.ProductSN, expected.Fact.EventId,
                        "上传超时但 MES 已有对应入库证据。", "核对投递回执和入库审计。"));
                }

                var effective = mesRows.Where(fact => KeyOf(fact).Equals(key) && IsEffective(fact.Status)).ToArray();
                if (effective.Length > 1)
                {
                    findings.Add(new Finding("mismatch", "L4", key.ProductSN, expected.Fact.EventId,
                        "MES 同一业务键存在多个当前生效记录。", "人工核对版本和状态机。", effective[0].EventId));
                    continue;
                }

                if (effective.Length == 1)
                {
                    var actual = effective[0];
                    if (actual.EventId == expected.Fact.EventId && actual.ServerVersion == expected.Version)
                    {
                        matched++;
                        var fact = expected.Fact;
                        if (snapshot.PreviousMissing?.Contains(fact.EventId) == true)
                            findings.Add(new("late_arrival", "L1", key.ProductSN, fact.EventId,
                                "上次截止时未匹配，复查已入库。", "保留原报告，核对消费时间。"));
                        if (snapshot.Change is { } change && change.WorkOrderId == snapshot.WorkOrderId &&
                            change.From == fact.RuleVersion && fact.TestTime < change.EffectiveAt &&
                            change.EffectiveAt <= snapshot.AsOf && fact.Readings.Length == 8)
                        {
                            var values = fact.Readings.Select(x => decimal.Parse(x, System.Globalization.CultureInfo.InvariantCulture));
                            var revised = values.Any(x => x > change.Limit) ? "FAIL" : "PASS";
                            if (revised != fact.TestResult)
                                findings.Add(new("standard_changed", "L1", key.ProductSN, fact.EventId,
                                    $"原判 {change.From} {fact.TestResult}，按 {change.To} 上限 {change.Limit} dB 试算 {revised}。",
                                    "保留原判，提交工艺复核。"));
                        }
                        continue;
                    }

                    if (actual.ServerVersion is null)
                    {
                        findings.Add(new Finding("review", "L4", key.ProductSN, expected.Fact.EventId,
                            "MES 当前结果缺少权威版本。", "人工核对版本来源。", actual.EventId));
                    }
                    else
                    {
                        findings.Add(new Finding("mismatch", "L4", key.ProductSN, expected.Fact.EventId,
                            "期望末次与 MES 当前生效事件或版本不一致。", "核对事件引用和版本历史。", actual.EventId));
                    }

                    continue;
                }

                if (mesById.ContainsKey(expected.Fact.EventId))
                {
                    if (queueRowsForEvent.Any(row => row.TimedOut)) continue;
                    findings.Add(new Finding("mismatch", "L4", key.ProductSN, expected.Fact.EventId,
                        "MES 已见事件但未标记为当前生效。", "核对业务状态和版本历史。"));
                    continue;
                }

                var canCallPending = sourceComplete && received is not null && quality is not null &&
                    !received.Contains(expected.Fact.EventId) && !quality.Contains(expected.Fact.EventId) &&
                    queueRowsForEvent.Length > 0 &&
                    queueRowsForEvent.All(row => row.State == "pending" && row.Attempts == 0 && !row.TimedOut);
                if (snapshot.MesRejected?.Contains(expected.Fact.EventId) == true &&
                    quality?.Contains(expected.Fact.EventId) == true && received?.Contains(expected.Fact.EventId) == true)
                    findings.Add(new("mes_dead_letter", "L1", key.ProductSN, expected.Fact.EventId,
                        "MES 消费拒绝并投向死信队列，QMS 已记录。", "核对 MES 消费日志和死信记录。"));
                else if (canCallPending)
                {
                    findings.Add(new Finding("pending", "L1", key.ProductSN, expected.Fact.EventId,
                        "工位尚未发送这条记录。", "检查工位网络连接，恢复后核对接入回执。"));
                }
                else
                {
                    findings.Add(new Finding("unknown", "L4", key.ProductSN, expected.Fact.EventId,
                        "证据不完整或队列状态无法证明待上传。", "沿队列、回执和入库审计补齐证据。"));
                }
            }

            foreach (var mes in mesRows.OrderBy(fact => fact.EventId))
            {
                if (idConflictIds.Contains(mes.EventId)) continue;
                if (!testsById.TryGetValue(mes.EventId, out var test))
                {
                    findings.Add(new Finding("extra", "L1", mes.ProductSN, mes.EventId,
                        "MES 存在测试快照中没有的事件。", "核对来源范围和入库审计。"));
                    continue;
                }

                if (!KeyOf(test).Equals(KeyOf(mes)))
                {
                    findings.Add(new Finding("mismatch", "L4", test.ProductSN, mes.EventId,
                        "MES 事件业务键与测试事件不一致。", "人工核对事件归属。", mes.EventId));
                }
            }
        }

        return new Comparison(
            tests.Select(fact => fact.EventId).Distinct().Count(),
            nodes.Values.Select(node => node.Key).Distinct().Count(),
            testsById.Values.Count(fact => fact.PreviousEventId is not null),
            mesReachable ? matched : null,
            mesReachable ? mesEffective : null,
            findings.Distinct().OrderBy(finding => finding.ProductSN, StringComparer.Ordinal)
                .ThenBy(finding => finding.EventId).ThenBy(finding => finding.Kind, StringComparer.Ordinal)
                .ThenBy(finding => finding.Summary, StringComparer.Ordinal).ToArray(),
            warnings.Distinct().ToArray());
    }

    private static ResultKey KeyOf(TestFact fact) => new(fact.ProductSN, fact.ProcessCode, fact.RouteVisit);

    private static ResultKey KeyOf(MesFact fact) => new(fact.ProductSN, fact.ProcessCode, fact.RouteVisit);

    private static bool IsFail(string result) => string.Equals(result, "FAIL", StringComparison.OrdinalIgnoreCase);

    private static bool IsKnownResult(string result) =>
        string.Equals(result, "PASS", StringComparison.OrdinalIgnoreCase) || IsFail(result);

    private static bool IsEffective(string status) => string.Equals(status, "effective", StringComparison.OrdinalIgnoreCase);

    private static string SharedText<T>(T[] rows, Func<T, string> selector)
    {
        var values = rows.Select(selector).Distinct(StringComparer.Ordinal).ToArray();
        return values.Length == 1 ? values[0] : string.Empty;
    }
}
