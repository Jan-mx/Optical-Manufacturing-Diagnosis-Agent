using Json.Schema;
using Npgsql;
using System.Text.Json;

namespace Omda.Management;

internal static class RulesApi
{
    private static readonly JsonSchema Contract = JsonSchema.FromText(
        File.ReadAllText(Path.Combine(AppContext.BaseDirectory,"contracts","rule.v1.schema.json")));
    private sealed record Rule(Guid RuleId,string Kind, JsonElement Scope, JsonElement Spec,int Version,
        string Status,Guid CreatedBy,Guid? ApprovedBy,DateTime CreatedAt,DateTime? EffectiveAt,Guid? Supersedes);
    private const string Columns = "rule_id,kind,scope,spec,version,status,created_by,approved_by,created_at,effective_at,supersedes";
    private static Rule Read(NpgsqlDataReader r) => new(r.GetGuid(0),r.GetString(1),
        JsonSerializer.Deserialize<JsonElement>(r.GetString(2)),JsonSerializer.Deserialize<JsonElement>(r.GetString(3)),
        r.GetInt32(4),r.GetString(5),r.GetGuid(6),r.IsDBNull(7)?null:r.GetGuid(7),r.GetDateTime(8),
        r.IsDBNull(9)?null:r.GetDateTime(9),r.IsDBNull(10)?null:r.GetGuid(10));

    private static bool Visible(AuthUser user,JsonElement scope) =>
        scope.GetProperty("factoryId").GetString()==user.FactoryId && scope.GetProperty("lineId").GetString()==user.LineId;
    private static IResult Denied() => Results.StatusCode(403);
    private static NpgsqlCommand Command(NpgsqlConnection db,string sql,params object[] values)
    {
        var cmd=db.CreateCommand();
        cmd.CommandText=sql;
        foreach(var value in values) cmd.Parameters.AddWithValue(value);
        return cmd;
    }

    public static void Map(WebApplication app,Func<NpgsqlDataSource?> source)
    {
        var group=app.MapGroup("/api/v1/rules");
        group.MapGet("",async (HttpContext ctx,string? status,string? kind) =>
        {
            var user=ctx.GetUser()!;
            await using var db=await source()!.OpenConnectionAsync();
            await using var cmd=Command(db,$"""
                SELECT {Columns} FROM mgmt.rules WHERE scope->>'factoryId'=$1 AND scope->>'lineId'=$2
                  AND ($3='' OR status=$3) AND ($4='' OR kind=$4) ORDER BY created_at DESC
                """,user.FactoryId!,user.LineId!,status??"",kind??"");
            await using var rows=await cmd.ExecuteReaderAsync();
            var result=new List<Rule>();
            while(await rows.ReadAsync()) result.Add(Read(rows));
            return result;
        });
        group.MapGet("/{id:guid}",async Task<IResult>(HttpContext ctx,Guid id) =>
        {
            await using var db=await source()!.OpenConnectionAsync();
            var rule=await Find(db,id);
            if(rule is null || !Visible(ctx.GetUser()!,rule.Scope)) return Results.NotFound();
            await using var cmd=Command(db,"SELECT action,actor,at,detail FROM mgmt.rule_events WHERE rule_id=$1 ORDER BY at",id);
            await using var rows=await cmd.ExecuteReaderAsync();
            var events=new List<object>();
            while(await rows.ReadAsync()) events.Add(new {action=rows.GetString(0),actor=rows.GetGuid(1),
                at=rows.GetDateTime(2),detail=JsonSerializer.Deserialize<JsonElement>(rows.GetString(3))});
            return Results.Ok(new {rule,events});
        });
        group.MapPost("",(HttpContext ctx,JsonElement body)=>Write(source()!,ctx.GetUser()!,null,"create",body));
        group.MapPut("/{id:guid}",(HttpContext ctx,Guid id,JsonElement body)=>Write(source()!,ctx.GetUser()!,id,"edit",body));
        group.MapPost("/evaluate",Evaluate);
        foreach(var action in new[]{"submit","approve","reject","publish","rollback"})
            group.MapPost("/{id:guid}/"+action,(HttpContext ctx,Guid id,JsonElement? body)=>
                Write(source()!,ctx.GetUser()!,id,action,body??JsonSerializer.SerializeToElement(new {})));
    }

    private static async Task<Rule?> Find(NpgsqlConnection db,Guid id)
    {
        await using var cmd=Command(db,$"SELECT {Columns} FROM mgmt.rules WHERE rule_id=$1",id);
        await using var rows=await cmd.ExecuteReaderAsync();
        return await rows.ReadAsync()?Read(rows):null;
    }

    private static bool Valid(JsonElement body) =>
        Contract.Evaluate(body,new EvaluationOptions{RequireFormatValidation=true}).IsValid &&
        (body.GetProperty("kind").GetString()!="channel_limit" ||
         (body.GetProperty("spec").GetProperty("low").TryGetDecimal(out var low) &&
          body.GetProperty("spec").GetProperty("high").TryGetDecimal(out var high) && low<=high));

    private static async Task<IResult> Write(NpgsqlDataSource source,AuthUser user,Guid? id,string action,JsonElement body)
    {
        var author=action is "create" or "edit" or "submit";
        if(user.Role!="admin" && user.Role!=(author?"process_engineer":"quality_engineer") &&
           !(action=="submit" && user.Role=="quality_engineer")) return Denied();
        if(user.DeviceIds.Length>0) return Denied();
        if(body.ValueKind!=JsonValueKind.Object) return Results.BadRequest();
        await using var db=await source.OpenConnectionAsync();
        await using var tx=await db.BeginTransactionAsync();
        // Serialize version allocation and transitions across all service instances.
        await using var guard=Command(db,"SELECT pg_advisory_xact_lock(730234916007)");
        await guard.ExecuteNonQueryAsync();
        var previous=id.HasValue?await Find(db,id.Value):null;
        if(id.HasValue && (previous is null || !Visible(user,previous.Scope))) return Results.NotFound();
        if(!author && previous!.CreatedBy==user.UserId) return Results.Json(new {code="SELF_APPROVAL"},statusCode:403);
        if(author && previous!=null && previous.CreatedBy!=user.UserId) return Denied();
        var target=id??Guid.NewGuid();
        var reason="";
        if(action=="reject" && (!body.TryGetProperty("reason",out var why) || why.ValueKind!=JsonValueKind.String ||
            string.IsNullOrWhiteSpace(reason=why.GetString()!) || reason.Length>500)) return Results.BadRequest();
        if(action is "create" or "edit" or "rollback")
        {
            if(action=="rollback" && previous!.Status!="retired") return Results.Conflict();
            if(action=="edit" && previous!.Status!="draft") return Results.Conflict();
            if(action!="rollback" && !Valid(body)) return Results.UnprocessableEntity();
            var kind=action=="rollback"?previous!.Kind:body.GetProperty("kind").GetString()!;
            var scope=action=="rollback"?previous!.Scope:body.GetProperty("scope");
            var spec=action=="rollback"?previous!.Spec:body.GetProperty("spec");
            if(!Visible(user,scope)) return Denied();
            if(action=="edit")
            {
                if(kind!=previous!.Kind || !JsonElement.DeepEquals(scope,previous.Scope)) return Results.Conflict();
                await using var edit=Command(db,"UPDATE mgmt.rules SET spec=$2::jsonb WHERE rule_id=$1",target,spec.GetRawText());
                await edit.ExecuteNonQueryAsync();
            }
            else
            {
                target=Guid.NewGuid();
                await using var create=Command(db,"""
                    INSERT INTO mgmt.rules(rule_id,kind,scope,spec,version,status,created_by,supersedes)
                    SELECT $1,$2,$3::jsonb,$4::jsonb,coalesce(max(version),0)+1,'draft',$5,
                        (SELECT rule_id FROM mgmt.rules WHERE kind=$2 AND scope=$3::jsonb AND status='active')
                    FROM mgmt.rules WHERE kind=$2 AND scope=$3::jsonb
                    """,target,kind,scope.GetRawText(),spec.GetRawText(),user.UserId);
                await create.ExecuteNonQueryAsync();
            }
        }
        else
        {
            var next=(previous!.Status,action) switch {
                ("draft","submit")=>"pending",("pending","approve")=>"approved",
                ("pending","reject")=>"draft",("approved","publish")=>"active",_=>null};
            if(next is null) return Results.Conflict();
            var effective=DateTime.UtcNow;
            if(action=="publish")
            {
                if(body.TryGetProperty("effectiveAt",out var date) &&
                    (date.ValueKind!=JsonValueKind.String || !date.TryGetDateTimeOffset(out var time) ||
                     (effective=time.UtcDateTime)<previous.CreatedAt || effective>DateTime.UtcNow))
                    return Results.UnprocessableEntity();
                await using var current=Command(db,"SELECT rule_id FROM mgmt.rules WHERE kind=$1 AND scope=$2::jsonb AND status='active'",
                    previous.Kind,previous.Scope.GetRawText());
                if((Guid?)await current.ExecuteScalarAsync()!=previous.Supersedes) return Results.Conflict();
                if(previous.Supersedes is Guid old)
                {
                    await using var retire=Command(db,"UPDATE mgmt.rules SET status='retired' WHERE rule_id=$1",old);
                    await retire.ExecuteNonQueryAsync();
                    await Audit(db,old,"retire",user.UserId,new {replacement=target});
                }
            }
            await using var update=Command(db,"""
                UPDATE mgmt.rules SET status=$2, approved_by=CASE WHEN $2='approved' THEN $3 ELSE approved_by END,
                effective_at=CASE WHEN $2='active' THEN $4 ELSE effective_at END WHERE rule_id=$1
                """,target,next,user.UserId,effective);
            await update.ExecuteNonQueryAsync();
        }
        var result=await Find(db,target);
        await Audit(db,target,action,user.UserId,new {reason,previous,result});
        await tx.CommitAsync();
        return Results.Ok(result);
    }

    private static async Task Audit(NpgsqlConnection db,Guid id,string action,Guid actor,object detail)
    {
        await using var cmd=Command(db,"INSERT INTO mgmt.rule_events(rule_id,action,actor,detail) VALUES ($1,$2,$3,$4::jsonb)",
            id,action,actor,JsonSerializer.Serialize(detail,RuleSpecJson.Options));
        await cmd.ExecuteNonQueryAsync();
    }

    private static IResult Evaluate(HttpContext ctx,JsonElement body)
    {
        if(ctx.GetUser()!.Role is not ("admin" or "quality_engineer" or "process_engineer")) return Denied();
        try
        {
            var spec=body.GetProperty("spec");
            var kind=spec.TryGetProperty("channel",out var channel)?"channel_limit":"completeness";
            if(!Valid(JsonSerializer.SerializeToElement(new {kind,spec,scope=new {factoryId="SIM",lineId="L2",productModel="CWDM"}})))
                return Results.UnprocessableEntity();
            var values=body.GetProperty("sample").GetProperty("readings").EnumerateArray()
                .ToDictionary(r=>r.GetProperty("channel").GetInt32(),r=>r.GetProperty("value").GetDecimal());
            if(values.Keys.Any(k=>k<1 || k>8)) return Results.UnprocessableEntity();
            if(kind=="completeness") return Results.Ok(new {result=values.Count==8?"PASS":"PENDING",evaluated=Array.Empty<object>()});
            var n=channel.GetInt32();
            if(!values.TryGetValue(n,out var value)) return Results.Ok(new {result="PENDING",evaluated=Array.Empty<object>()});
            var pass=value>=spec.GetProperty("low").GetDecimal() && value<=spec.GetProperty("high").GetDecimal();
            return Results.Ok(new {result=pass?"PASS":"FAIL",evaluated=new[]{new {channel=n,value,limit=spec,pass}}});
        }
        catch(Exception ex) when(ex is ArgumentException or KeyNotFoundException or InvalidOperationException or FormatException)
        { return Results.UnprocessableEntity(); }
    }
}

internal static class RuleSpecJson
{
    internal static readonly JsonSerializerOptions Options=new(JsonSerializerDefaults.Web);
}
