"""Serialize only the measurement fields used by the portable HTML viewer."""
from datetime import datetime
import json
import math
from pathlib import Path
import re
from observe import speed, forward_speed, events_for

def render(session,rows,summary,path):
    from incidents import sanitize
    def num(v,n=2):
        return round(v,n) if isinstance(v,(float,int)) and math.isfinite(v) else None

    start,end=summary["window_ms"]
    stamp=datetime.fromtimestamp(start/1000)
    clock=((stamp.hour*60+stamp.minute)*60+stamp.second)*1000+start%1000
    vehicle=next((e["note"] for e in reversed(list(events_for(session))) if e["kind"]=="vehicle-request"
                  and e["ms"]<=end and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+",e["note"])),None)
    trace=[]
    for r in rows:
        pose=r.get("flyme",r.get("vehicle",r.get("player",{})))
        entity=r.get("vehicle",r.get("player",{}))
        server=r.get("server",{})
        trace.append([r["ms"]-start,r["tick"],speed(r),pose.get("roll"),r.get("dtMs"),
                      num(r.get("maxFrameMs")),r["fps"],num(pose.get("yaw")),num(pose.get("pitch")),
                      r["mode"],r.get("keys",[]),[num(v) for v in entity.get("pos",[])],
                      r["ms"]-server["ms"] if server else None, r.get("game"),server.get("game"),
                      bool(r.get("action")),r["paused"],r["focused"],r["screen"],forward_speed(r),
                      r.get("osForeground"),r.get("cursorLocked"),r.get("held"),server.get("seq"),
                      [num(sum(d[i] for d in r["input"]["mouse"])) for i in (0,1)] if r.get("input") else None,
                      r.get("replayIndex"),r.get("observer")])
    events=[dict(t=row["ms"]-start,kind=row["kind"],note=sanitize(row["note"])) for row in summary["events"]
            if row["kind"] in ("transfer","mark","interrupted","world-ready","vehicle-request","stop","cursor-release","hold","resume","replay")]
    warnings=[dict(t=row["ms"]-start,kind="log",note=sanitize(row["message"])) for row in summary["warnings"]]
    warnings.extend(dict(t=a["ms"]-start,kind=a["type"],note=sanitize(a["note"])) for a in summary.get("alerts",[]))
    data={
        "date":stamp.strftime("%Y.%m.%d"),"clock":clock,"duration":end-start,"vehicle":vehicle,
        "handoff":summary["handoff"],"samples":summary["samples"], "missing":summary["missing_ticks"],
        "server":summary["server_stream"],"input":summary["input_samples"],
        "hold":summary.get("return_hold"),"index":summary.get("handoff_index"),"count":summary.get("handoff_count"),
        "incomplete":summary["window_incomplete"],"automatic":summary["automatic_ticks"],
        "anchor":summary["anchor_ms"]-start,"game":session.meta["minecraft"], "loader":session.meta["loader"],
        "mods":{m["id"]:m["version"] for m in session.meta["mods"]},"rows":trace,
        "events":sorted(events+warnings,key=lambda e:e["t"])}
    payload=json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    payload=payload.replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    template=(Path(__file__).resolve().parents[1]/"assets/timeline.html").read_text(encoding="utf-8")
    with path.open("x",encoding="utf-8") as result:
        result.write(template.replace("{{TRACE_DATA}}",payload))
