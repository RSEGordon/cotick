"""Read-only telemetry, event windows and rotation-aware log follow."""
from __future__ import annotations
from collections import Counter
import csv
from datetime import datetime,timedelta
import json
import math
from pathlib import Path
import re
import time
from control import complete_lines, now_ms, tail
from runtime import check

DIAGNOSTIC = r"/WARN\]|/ERROR\]|/FATAL\]|Exception\b|Caused by|GLFW error|Can't keep up|\[(?:CoTick|MC-LAB)\]|\[BENCH\]|\[PASSES\]|\[LAB\]"
SENSITIVE = re.compile(r"(?i)(?:--accessToken|authorization|bearer\s|(?:refresh|session|access)[_-]?token|client[_-]?secret|password|private[_-]?key)")
CHAT = re.compile(r"(?i)\[CHAT\]|<[^>]{1,32}> ")


def emit(row):
    print(json.dumps(row, ensure_ascii=False, separators=(",",":"), allow_nan=False), flush=True)


class Cursor:
    """Track file identity plus a short prefix at the last offset. Never replay a partial line."""
    def __init__(self,path,skip_old=True):
        self.path = Path(path)
        self.identity = None
        self.offset = 0
        self.anchor = b""
        self.fragment = b""
        self.partial = False
        if skip_old:
            self.poll(baseline=True)

    def poll(self,baseline=False):
        try:
            import os
            with self.path.open("rb") as f:
                stat = os.fstat(f.fileno())
                ident = (stat.st_dev,stat.st_ino)
                size = f.seek(0,2)
                rotated = self.identity is not None and (ident!=self.identity or size<self.offset)
                if self.anchor and not rotated:
                    f.seek(self.offset-len(self.anchor))
                    rotated = f.read(len(self.anchor))!=self.anchor
                if rotated:
                    self.offset=0
                    self.fragment=b""
                    self.partial=False
                self.identity=ident
                if baseline:
                    self.offset=size
                f.seek(self.offset)
                chunk = f.read(1024*1024) if not baseline else b""
                self.offset += len(chunk)
                f.seek(max(0,self.offset-80))
                self.anchor = f.read(min(80,self.offset))
                if baseline:
                    self.partial=bool(self.anchor and not self.anchor.endswith(b"\n"))
                data=self.fragment+chunk
                lines=data.split(b"\n")
                self.fragment=lines.pop()
                if self.partial and lines:
                    lines.pop(0)
                    self.partial=False
                if len(self.fragment)>65536:
                    self.fragment=b""
                    self.partial=True
                return rotated,lines
        except (FileNotFoundError,PermissionError):
            return False,[]


def log_rows(cursor,pattern):
    rotated,lines=cursor.poll()
    if rotated:
        yield {"log":"rotated","observed_ms":now_ms()}
    for line in lines:
        text=line.decode("utf-8","replace").strip()
        if pattern.search(text) and not CHAT.search(text):
            yield {"log":"[敏感行省略]" if SENSITIVE.search(text) else text[:560], "observed_ms":now_ms()}


def visible_event(data):
    return {k:v for k,v in data.items() if k not in ("session","pid")}


def snapshot(row):
    info = {k:row[k] for k in ("tick","mode","epoch","ms","game","fps","visible","focused","ready","paused",
                            "screen","movement","keys","dropped","flyme","fresh","age_ms","foregroundVerified",
                            "held","hud","observer","alerts","markers","replayIndex","cursorLocked","captureAllowed",
                            "clickRequired","osForeground","cursorWarning","jagger") if k in row}
    entity = row.get("vehicle",row.get("player",{}))
    if entity:
        info.update(subject=entity["type"],pos=[round(v,3) for v in entity["pos"]],
                    yaw=round(entity["yaw"],2),pitch=round(entity["pitch"],2))
    if row.get("server"):
        info["server_tick"] = row["server"]["tick"]
        info["server_game"] = row["server"]["game"]
        info["server_age_ms"] = row["ms"]-row["server"]["ms"]
    return info


def interval_alerts(rows,threshold):
    for sample in rows:
        if not sample.get("ready") or sample.get("paused"):
            continue
        dt=sample.get("dtMs",0)
        frame=sample.get("maxFrameMs",0)
        if max(dt,frame)>=threshold:
            yield {"gap":snapshot(sample), "tick_interval_ms":round(dt,2),"max_frame_interval_ms":round(frame,2)}


def watch(session,seconds,interval,pattern=DIAGNOSTIC,until_back=False,recent=None,gap_ms=200):
    check(.2<=interval<=60 and 0<seconds<=3600,"观察时间 0–3600 秒，摘要间隔 0.2–60 秒")
    check((recent is None or 0<=recent<=3600) and 50<=gap_ms<=60000,"回读最近 0–3600 秒，长间隔提示阈值 50–60000 毫秒")
    regex = re.compile(pattern,re.I)
    cursor = Cursor(session.root/"client.log")
    events = Cursor(session.bus/"events.jsonl")
    end=time.monotonic()+seconds
    next_show=0
    previous=None
    seen_human=False
    default=recent is None
    if default:
        handoffs=[e for e in events_for(session) if e["kind"]=="transfer" and e["mode"] in ("USER","VIEW")]
        if handoffs:
            seen_human=True
            recent=max(.001,(now_ms()-handoffs[-1]["ms"])/1000)
        else:
            recent=5
    since=handoffs[-1]["ms"] if default and handoffs else now_ms()-round(recent*1000)
    alerts=Cursor(session.bus/"alerts.jsonl")
    emit({"armed":session.observer(),"reading_from_ms":since})
    last_tick=-1
    if recent:
        start=now_ms()
        from incidents import records
        for a in records(session,"alerts"):
            if since<=a["ms"]<=start: emit({"recent_alert":a})
        for e in events_for(session):
            if since<=e["ms"]<=start:
                emit({"recent_event":e})
        for warning in list(warnings(session,since,start))[-10:]:
            if regex.search(warning["message"]) or pattern==DIAGNOSTIC:
                emit({"recent_log":warning})
    while True:
        for raw in alerts.poll()[1]:
            for a in complete_lines(raw+b"\n"):
                if session.valid(a): emit({"alert":visible_event(a)})
        for row in log_rows(cursor,regex):
            emit(row)
        _,lines=events.poll()
        for raw in lines:
            for e in complete_lines(raw+b"\n"):
                if session.valid(e):
                    emit({"event":visible_event(e)})
        now=time.monotonic()
        row=session.status()
        if row.get("tick",0)>last_tick and "ms" in row:
            batch=[r for r in between(session,since,row["ms"]) if last_tick<r["tick"]<=row["tick"]]
            for alert in interval_alerts(batch,gap_ms):
                emit(alert)
            since=row["ms"]
            last_tick=row["tick"]
        state=tuple(row.get(k) for k in ("live","fresh","mode","epoch","paused","screen","focused","ready","dropped"))
        if state!=previous or now>=next_show:
            emit({"sample":snapshot(row), "live":row["live"]})
            previous=state
            next_show=now+interval
        if row.get("fresh") and row.get("mode") in ("VIEW","USER"):
            seen_human=True
        if until_back and seen_human and row.get("fresh") and row.get("mode")=="AGENT":
            return "returned"
        if not row["live"]:
            return "exited"
        if now>=end:
            return "window-ended"
        time.sleep(min(.18,end-now))


def follow(path,seconds,pattern=DIAGNOSTIC):
    check(0<seconds<=3600 and path.is_file(), "指定现有日志，观察时间 0–3600 秒")
    regex=re.compile(pattern,re.I)
    cursor=Cursor(path)
    end=time.monotonic()+seconds
    emit({"baseline_ms":now_ms(),"offset":cursor.offset})
    count=0
    while True:
        for row in log_rows(cursor,regex):
            emit(row)
            count+=1
        left=end-time.monotonic()
        if left<=0:
            return {"matched":count,"offset":cursor.offset,"end_ms":now_ms()}
        time.sleep(min(.25,left))


def events_for(session):
    try:
        with (session.bus/"events.jsonl").open("rb") as file:
            for raw in file:
                for row in complete_lines(raw):
                    if session.valid(row):
                        yield visible_event(row)
    except FileNotFoundError:
        return


def between(session,start,end,stream="ticks"):
    """Tail-first scan for ordinary live windows. Never borrow a different run's data."""
    selected=[]
    for path in session.parts(stream)[::-1]:
        try:
            with path.open("rb") as f:
                stop=length=f.seek(0,2)
                carry=b""
                done=False
                while stop and not done:
                    start_pos=max(0,stop-262144)
                    f.seek(start_pos)
                    block=f.read(stop-start_pos)+carry
                    lines=block.split(b"\n")
                    if stop==length:
                        lines.pop()  # final fragment or terminating newline
                    carry=lines.pop(0) if start_pos else b""
                    for raw in reversed(lines):
                        if not raw:
                            continue
                        try:
                            row=json.loads(raw)
                        except ValueError:
                            continue
                        if not session.valid(row):
                            continue
                        if row["ms"]<start:
                            done=True
                            break
                        if row["ms"]<=end:
                            selected.append(row)
                    stop=start_pos
                if done:
                    break
        except FileNotFoundError:
            continue
    return selected[::-1]


def speed(row):
    f=row.get("flyme",{})
    v=[f.get("velocity"+k) for k in "XYZ"]
    if all(isinstance(x,(int,float)) and math.isfinite(x) for x in v):
        return math.hypot(*v)*20


def forward_speed(row):
    f=row.get("flyme",{})
    if speed(row) is None or not all(isinstance(f.get(k),(float,int)) for k in ("yaw","pitch")):
        return None
    yaw,pitch=map(math.radians,(f["yaw"],f["pitch"]))
    return 20*(math.cos(pitch)*(f["velocityZ"]*math.cos(yaw)-f["velocityX"]*math.sin(yaw))
               -f["velocityY"]*math.sin(pitch))


def csv_export(rows,path,anchor):
    def field(record,keys):
        for k in keys:
            if not isinstance(record,dict):
                return None
            record=record.get(k)
        return record
    fields=["ms","tick","mode","epoch","ready","paused","visible","focused","screen","game","fps","dtMs",
            "maxFrameMs","dropped","keys","movement","player.pos","player.vel","player.yaw","player.pitch",
            "vehicle.type","vehicle.pos","vehicle.vel","server.tick","server.game","server.ms","server.player.pos",
            "monoNs","world","seq","dim","held","server.seq","server.paused","observer","hud","alerts","markers",
            "cursorLocked","osForeground","captureAllowed","clickRequired","releaseCount","lastReleaseMs",
            "input.down","input.clicks","input.mouse","input.buttons","input.wheel","input.pad","replayIndex","replayLength","jagger",
            "server.vehicle.pos","flyme.roll","flyme.pitch","flyme.yaw","flyme.velocityX","flyme.velocityY","flyme.velocityZ"]
    with path.open("x",encoding="utf-8-sig",newline="") as handle:
        out=csv.writer(handle)
        out.writerow(["relative_ms","time_local","flyme_blocks_per_s_20tps","forward_blocks_per_s_20tps","server_age_ms","action",*fields])
        for row in rows:
            values=[]
            for name in fields:
                value=field(row,name.split("."))
                if isinstance(value,(list,dict)):
                    value=json.dumps(value,ensure_ascii=False)
                if isinstance(value,str) and value.startswith(("=","+","-","@","\t","\r")):
                    value="'"+value
                values.append(value)
            out.writerow([row["ms"]-anchor,datetime.fromtimestamp(row["ms"]/1000).isoformat(timespec="milliseconds"),
                          speed(row),forward_speed(row),row["ms"]-row["server"]["ms"] if "server" in row else None, bool(row.get("action")),*values])


def peak(rows, key):
    available=[row for row in rows if isinstance(row.get(key),(float,int))]
    if available:
        row=max(available,key=lambda item:item[key])
        return {"tick":row["tick"],"ms":round(row[key],2),"mode":row["mode"]}


def handoff_spans(events):
    spans=[]
    for e in events:
        if e["kind"]!="transfer": continue
        if e["mode"]=="USER":
            if not spans or spans[-1][1] is not None: spans.append([e,None])
        elif spans and spans[-1][1] is None: spans[-1][1]=e
    return spans


def handoff_period(events,latest,index=0):
    spans=handoff_spans(events)
    check(spans and 0<=index<=len(spans),"没有匹配的接手段，使用 events 核实")
    entry,leave=spans[index-1]
    return entry["ms"],leave["ms"] if leave else latest


def hold_summary(session,events,hold,latest):
    anchor=hold["ms"]
    stop=next((e for e in events if e["ms"]>=anchor and e["kind"] in ("resume","stop")),None)
    end=min(latest,stop["ms"] if stop else latest)
    selected=[r for r in between(session,anchor,end) if r.get("held") and r.get("paused")
              and r.get("server",{}).get("paused") and -500<=r["ms"]-r["server"]["ms"]<2000]
    server=[r for r in between(session,anchor,end,"server") if r.get("paused")]
    summary={"epoch":hold["epoch"],"cause":hold["note"],"ms":anchor,"end_ms":end,"ticks":len(selected),
             "server_samples":len(server),"stable":None}
    if not selected or not server:
        from incidents import records
        persisted=next((r for r in records(session,"holds") if r["epoch"]==hold["epoch"] and
                        anchor<=r["start_ms"]<=end),None)
        if persisted: summary["observer_history"]=persisted
        return summary
    def pose(row): return row.get("vehicle",row.get("player",{})).get("pos")
    if not pose(hold) or any(not pose(r) for r in selected+server): return summary
    c0,s0=pose(selected[0]),pose(server[0])
    cd=max(math.dist(c0,pose(r)) for r in selected)
    sd=max(math.dist(s0,pose(r)) for r in server)
    gap=max(math.dist(pose(hold),pose(r)) for r in selected)
    elapsed=selected[-1]["ms"]-selected[0]["ms"]
    clocks={r["tick"] for r in server}
    seq=server_stats(selected,server)
    missing=sum(max(0,b["tick"]-a["tick"]-1) for a,b in zip(selected,selected[1:]))
    summary.update(first_both_paused_ms=selected[0]["ms"]-anchor,duration_ms=elapsed,server_tick=server[0]["tick"],
        tick_advanced=len(clocks)>1,max_client_drift=round(cd,6),max_server_drift=round(sd,6),
        max_return_drift=round(gap,6),initial_endpoint_difference=round(math.dist(c0,s0),6),
        missing_records=missing+seq["missing_records"],stable=bool(elapsed>=500 and cd<=.001 and sd<=.001 and
        len(clocks)==1 and not missing and not seq["missing_records"] and not seq["out_of_order"]))
    return summary


def warnings(session,start,end):
    # Logs only specify a local second. Retain that uncertainty, never invent a millisecond.
    date=datetime.fromtimestamp(start/1000).replace(hour=0,minute=0,second=0,microsecond=0)
    pattern=re.compile(r"^\[(\d\d):(\d\d):(\d\d)\] \[[^\]]+/(WARN|ERROR|FATAL)\]: (.*)")
    try:
        with (session.root/"client.log").open(encoding="utf-8",errors="replace") as f:
            for line in f:
                match=pattern.match(line)
                if not match or CHAT.search(line) or SENSITIVE.search(line):
                    continue
                h,m,s,level,message=match.groups()
                when=date+timedelta(hours=int(h),minutes=int(m),seconds=int(s))
                ts=round(when.timestamp()*1000)
                if ts+999<start and (start-ts)>12*3600*1000:
                    ts+=86400000
                if ts<=end and ts+999>=start:
                    yield {"ms":ts,"precision_ms":1000,"level":level,"message":message[:260]}
    except FileNotFoundError:
        return


def server_stats(rows,server):
    embedded=[r["server"] for r in rows if "server" in r]
    stats={"embedded":len(embedded),"embedded_unique_ticks":len({(r.get("world"),r["tick"]) for r in embedded}),
           "independent":bool(server),"samples":len(server)}
    if not server: return stats
    gaps=[b["seq"]-a["seq"]-1 for a,b in zip(server,server[1:])]
    ticks=[b["tick"]-a["tick"] for a,b in zip(server,server[1:]) if a["world"]==b["world"] and not b["paused"]]
    stats.update(sequence=[server[0]["seq"],server[-1]["seq"]],ticks=[server[0]["tick"],server[-1]["tick"]],
        missing_records=sum(max(n,0) for n in gaps),out_of_order=sum(n<0 for n in gaps),
        missing_active_ticks=sum(max(n-1,0) for n in ticks),repeated_active_ticks=sum(n==0 for n in ticks),
        paused_samples=sum(r["paused"] for r in server),dropped_total=server[-1]["dropped"],
        peak_interval_ms=round(max((r.get("dtMs",0) for r in server if not r["paused"]),default=0),2))
    return stats


def report(session,before=5,after=3,mark=None,csv_path=None,handoff=False,html_path=None,server_csv=None,handoff_index=0):
    check(0<=before<=300 and 0<=after<=300 and before+after>0, "前后时间各限 0–300 秒")
    newest=session.latest()
    check(newest, "本局尚无完整样本")
    events=list(events_for(session))
    markers=[e for e in events if e["kind"]=="mark"]
    if handoff or handoff_index:
        check(mark is None,"不要同时指定标记和接手段")
        handoff=True
        start,end=handoff_period(events,newest["ms"],handoff_index)
        anchor=start
    elif mark is not None:
        if mark!="last":
            markers=[m for m in markers if m["note"]==mark or str(m["tick"])==mark]
        check(markers, "没有匹配的标记，使用 events 查看")
        anchor=markers[-1]["ms"]
    else:
        anchor=newest["ms"]
        after=0
    if not handoff:
        start,end=anchor-round(before*1000),anchor+round(after*1000)
    rows=between(session,start,end)
    if handoff:
        rows=[r for r in rows if r["mode"]=="USER"]
    check(rows,"该时段无样本，可能已轮换")
    nearest=min(rows,key=lambda row:abs(row["ms"]-anchor))
    gaps=[(b["tick"],b["tick"]-a["tick"]-1) for a,b in zip(rows,rows[1:]) if b["tick"]!=a["tick"]+1]
    changes=[]
    last=None
    for row in rows:
        signature=[row.get(k) for k in ("mode","epoch","movement","keys","screen","ready","paused","focused")]
        if signature!=last:
            changes.append({k:row[k] for k in ("tick","mode","movement","keys","screen","paused","focused") if k in row})
            last=signature
    summary={
        "pid":session.meta["pid"],"client":session.meta["minecraft"], "anchor_ms":anchor,
        "observed_relative_ms":[rows[0]["ms"]-anchor, rows[-1]["ms"]-anchor],
        "window_incomplete":rows[0]["ms"]>start+100 or rows[-1]["ms"]<end-100 or bool(gaps),
        "samples":len(rows),"ticks":[rows[0]["tick"],rows[-1]["tick"]],"missing_ticks":sum(v for _,v in gaps),
        "modes":dict(Counter(r["mode"] for r in rows)),"at_anchor":snapshot(nearest),
        "peak_tick_interval":peak(rows,"dtMs"),"peak_frame_interval":peak(rows,"maxFrameMs"),
        "server_samples":sum("server" in r for r in rows),"flyme_samples":sum("flyme" in r for r in rows),
        "events":[e for e in events if start<=e["ms"]<=end],
        "changes":changes[:30],"more_changes":max(0,len(changes)-30)}
    summary["automatic_ticks"]=sum(bool(r.get("action")) for r in rows)
    summary["dropped_total"]=rows[-1].get("dropped",0)
    summary["window_ms"]=[start,end]
    summary["handoff"]=handoff
    if handoff:
        spans=handoff_spans(events)
        summary["handoff_index"]=handoff_index or len(spans)
        summary["handoff_count"]=len(spans)
        entry,leave=spans[handoff_index-1]
        summary["handoff_event_ms"]=entry["ms"]
        summary["first_sample_delay_ms"]=rows[0]["ms"]-entry["ms"]
        if leave:
            hold=next((e for e in events if e["kind"]=="hold" and e["epoch"]==leave["epoch"]
                       and e["note"] in ("double-f9","released")),None)
            if hold: summary["return_hold"]=hold_summary(session,events,hold,newest["ms"])
    summary["warnings"]=list(warnings(session,start,end))[:100]
    server=between(session,start,end,"server")
    summary["server_stream"]=server_stats(rows,server)
    summary["input_samples"]=sum("input" in r for r in rows)
    from incidents import records
    summary["alerts"]=[a for a in records(session,"alerts") if start<=a["ms"]<=end][:100]
    summary["max_speed_20tps"]=max((v for r in rows if (v:=speed(r)) is not None),default=None)
    summary["peak_abs_roll"]=max((abs(r["flyme"]["roll"]) for r in rows if isinstance(r.get("flyme",{}).get("roll"),(float,int))),default=None)
    summary["min_forward_20tps"]=min((v for r in rows if (v:=forward_speed(r)) is not None),default=None)
    if html_path:
        check(not html_path.exists() and html_path.suffix.lower()==".html", "请指定新 .html 路径")
    if csv_path:
        check(not csv_path.exists() and csv_path.suffix.lower()==".csv", "请指定新 .csv 路径")
    if server_csv:
        check(server and not server_csv.exists() and server_csv.suffix.lower()==".csv" and
              (not csv_path or server_csv.resolve()!=csv_path.resolve()),"需要独立服务端数据和未占用的另一份 .csv 路径")
    for target in (csv_path,html_path,server_csv):
        if target:
            check(target.parent.is_dir(), f"输出目录不存在 {target.parent}")
    if html_path:
        try:
            from timeline import render
        except ImportError as e:
            raise ValueError(f"缺少 HTML 导出组件，请检查 Skill 包 {e}") from None
        render(session,rows,summary,html_path)
        summary["html"]=str(html_path.resolve())
    if csv_path:
        csv_export(rows,csv_path,anchor)
        summary["csv"]=str(csv_path.resolve())
    if server_csv:
        csv_export(server,server_csv,anchor)
        summary["server_csv"]=str(server_csv.resolve())
    return summary
