using Npgsql;
using System.Text.RegularExpressions;

namespace Optical.Manufacturing.Diagnosis.Ingestion;

internal static class Trace
{
    private static bool Valid(string key) => Regex.IsMatch(key, @"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\z");

    internal static void Map(WebApplication app)
    {
        var api = app.MapGroup("/api/v1/trace");
        api.AddEndpointFilter(async (call,next) =>
        {
            if (!StationAccess.HasToken(call.HttpContext,"TIMELINE_TOKEN")) return Results.Unauthorized();
            var scope=call.HttpContext.Request.Headers["X-Devices"];
            var devices=scope.ToString().Split(',',StringSplitOptions.RemoveEmptyEntries);
            if(scope.Count>0 && (devices.Length==0 || devices.Any(d=>d is not ("SIM-01" or "SIM-02" or "SIM-03"))))
                return Results.StatusCode(403);
            call.HttpContext.Items["devices"]=devices;
            try {return await next(call);}
            catch(KeyNotFoundException){return Results.NotFound();}
            catch(InvalidDataException){return Results.UnprocessableEntity();}
            catch(Exception e) when(e is TimeoutException or NpgsqlException){return Results.StatusCode(503);}
        });

        api.MapGet("/orders",async Task<IResult>(HttpContext ctx,int? limit,int? offset,NpgsqlDataSource db,
            IHttpClientFactory http,IConfiguration config,CancellationToken ct)=>
        {
            if(limit is <1 or >200 || offset<0) return Results.BadRequest();
            var keys=await Orders(ctx,db,limit??50,offset??0,"",ct);
            var at=DateTime.UtcNow;
            var rows=new List<object>();
            foreach(var key in keys)
            {
                var s=Filter(ctx,await LiveSource.Read(key,at,db,http,config,ct));
                if(s.Tests.Length==0) continue;
                rows.Add(new {workOrderId=key,factoryId="SIM",lineId="L2",stationId="S3",
                    firstTestAt=s.Tests.Min(t=>t.TestTime),lastTestAt=s.Tests.Max(t=>t.TestTime),
                    eventCount=s.Tests.Length,productCount=s.Tests.Select(t=>t.ProductSN).Distinct().Count(),
                    effectiveCount=s.Mes?.Count(m=>m.Status=="effective"),
                    disputedCount=s.Mes?.Where(m=>m.Status=="disputed").Select(m=>m.ProductSN).Distinct().Count()});
            }
            return Results.Ok(rows);
        });

        api.MapGet("/orders/{order}",async Task<IResult>(HttpContext ctx,string order,NpgsqlDataSource db,
            IHttpClientFactory http,IConfiguration config,CancellationToken ct)=>
        {
            if(!Valid(order)) return Results.BadRequest();
            var s=Filter(ctx,await LiveSource.Read(order,DateTime.UtcNow,db,http,config,ct));
            if(s.Tests.Length==0) return Results.NotFound();
            var comparison=Reconcile.Run(s);
            var products=s.Tests.GroupBy(t=>t.ProductSN).Select(g=>{
                var events=g.OrderBy(t=>t.TestTime).ThenBy(t=>t.EventId).ToArray();
                var first=events.First();
                var mes=(s.Mes??[]).Where(m=>g.Any(t=>t.EventId==m.EventId)).ToArray();
                var disputed=mes.Any(m=>m.Status=="disputed");
                var effective=mes.FirstOrDefault(m=>m.Status=="effective");
                var latest=events.FirstOrDefault(t=>t.EventId==effective?.EventId)??events.Last();
                return new {productSN=g.Key,firstEventId=first.EventId,latestEventId=latest.EventId,
                    attempts=events.Length,firstResult=first.TestResult,
                    latestResult=disputed?"PENDING":latest.TestResult,
                    status=disputed?"disputed":mes.FirstOrDefault(m=>m.EventId==latest.EventId)?.Status??"unknown"};
            }).ToArray();
            return Results.Ok(new {workOrderId=order,factoryId="SIM",lineId="L2",stationId="S3",
                firstTestAt=s.Tests.Min(t=>t.TestTime),lastTestAt=s.Tests.Max(t=>t.TestTime),
                eventCount=s.Tests.Length,productCount=products.Length,effectiveCount=comparison.MesEffective,
                disputedCount=products.Count(p=>p.status=="disputed"),products,
                pendingReview=comparison.Findings.Where(f=>f.Kind is "disputed" or "mismatch" or "missing_parent" or "review" or "standard_changed")
                    .Select(f=>new {f.ProductSN,f.EventId,f.Kind})});
        });

        api.MapGet("/products/{sn}",async Task<IResult>(HttpContext ctx,string sn,string? order,NpgsqlDataSource db,
            IHttpClientFactory http,IConfiguration config,CancellationToken ct)=>{
            if(!Valid(sn) || order!=null && !Valid(order)) return Results.BadRequest();
            var keys=order==null?await Orders(ctx,db,20,0,sn,ct):new List<string>{order};
            var history=new List<(DateTime At,object Event)>();
            var at=DateTime.UtcNow;
            foreach(var key in keys)
            {
                var s=Filter(ctx,await LiveSource.Read(key,at,db,http,config,ct));
                foreach(var t in s.Tests.Where(t=>t.ProductSN==sn))
                {
                    var m=s.Mes?.FirstOrDefault(item=>item.EventId==t.EventId);
                    history.Add((t.TestTime,new {workOrderId=key,t.EventId,t.TestTime,result=t.TestResult,t.AttemptNo,
                        t.PreviousEventId,t.BaseVersion,serverVersion=m?.ServerVersion,t.DeviceId,mesStatus=m?.Status??"unknown",
                        qmsRecorded=s.Quality?.Contains(t.EventId),t.RuleVersion,
                        readings=t.Readings.Select((value,i)=>new {channel=i+1,value})}));
                }
            }
            return history.Count==0?Results.NotFound():Results.Ok(new {productSN=sn,history=history.OrderBy(r=>r.At).Select(r=>r.Event)});
        });
    }

    private static Snapshot Filter(HttpContext ctx,Snapshot s)
    {
        var devices=(string[])ctx.Items["devices"]!;
        if(devices.Length==0) return s;
        var tests=s.Tests.Where(t=>devices.Contains(t.DeviceId)).ToArray();
        var ids=tests.Select(t=>t.EventId).ToHashSet();
        return s with {Tests=tests,Mes=s.Mes?.Where(m=>ids.Contains(m.EventId)).ToArray()};
    }

    private static async Task<List<string>> Orders(HttpContext ctx,NpgsqlDataSource db,int limit,int offset,string sn,CancellationToken ct)
    {
        await using var cmd=db.CreateCommand("""
            SELECT payload->>'workOrderId' FROM intake.events
            WHERE payload->>'factoryId'='SIM' AND payload->>'lineId'='L2' AND payload->>'stationId'='S3'
              AND (cardinality($1::text[])=0 OR payload->>'deviceId'=ANY($1))
              AND ($2='' OR payload->>'productSN'=$2)
            GROUP BY 1 ORDER BY max(received_at) DESC,1 LIMIT $3 OFFSET $4
            """);
        cmd.Parameters.AddWithValue((string[])ctx.Items["devices"]!);
        cmd.Parameters.AddWithValue(sn);
        cmd.Parameters.AddWithValue(limit);
        cmd.Parameters.AddWithValue(offset);
        await using var rows=await cmd.ExecuteReaderAsync(ct);
        var keys=new List<string>();
        while(await rows.ReadAsync(ct)) keys.Add(rows.GetString(0));
        return keys;
    }
}
