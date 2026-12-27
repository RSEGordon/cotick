"""Build local evidence windows from independent streams. No network, no mods/worlds copied."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
import json
import math
import os
import platform
import re
import secrets
import zipfile
from control import complete_lines
from runtime import check, clean, sha
from observe import between, CHAT, SENSITIVE, snapshot, visible_event, server_stats, events_for

def records(session,name):
    check(name in ("alerts","incidents","holds"),"未知事件类型")
    try:
        with (session.bus/(name+".jsonl")).open("rb") as f:
            for raw in f:
                for a in complete_lines(raw):
                    if session.valid(a): yield visible_event(a)
    except FileNotFoundError: pass


def public(row):
    out={k:v for k,v in row.items() if k not in {"session","pid","hwnd","action","events"}}
    if "action" in row: out["automated"]=bool(row["action"])
    return out


def config_hashes(root):
    # Metadata only. Never put file contents, the instance path, or user paths in a packet.
    config=root/"config"
    kept={}
    for p in sorted(config.rglob("*")) if config.is_dir() else ():
        try:
            if not p.is_file() or p.suffix.lower() not in (".toml",".json",".json5",".properties",".cfg",".conf",".yaml",".yml"): continue
            if p.is_symlink() or p.resolve()!=p or p.stat().st_size>2097152 or SENSITIVE.search(p.name): continue
            kept[p.relative_to(config).as_posix()]=sha(p)
            if len(kept)>=128: break
        except OSError: continue
    return kept


def environment(session):
    m=session.meta
    report={k:m[k] for k in ("minecraft","dataVersion","loader","game_sha256","scene","fps","size","packs",
        "flyme_dev","hotkeys","on_return","hud","captures","gamepad","gap_ms","scripts_version",
        "host","world_seed","world_hash","options_sha256","lib_sha256","config_inputs","java_version") if k in m}
    report["mods"]=[{k:r[k] for k in ("id","version","sha256")} for r in m["mods"]]
    report["config_at_export"]=config_hashes(session.root)
    return report


def sanitize(line):
    if SENSITIVE.search(line) or CHAT.search(line): return ""
    line=re.sub(r"(?i)(?:[A-Z]:[\\/]|file:/+|\\\\)[^\r\n]*","[local path]",line)
    line=re.sub(r"(?i)[a-z]+://\S+|[\w.%+-]+@[\w.-]+\.\w+|(?:\d{1,3}\.){3}\d{1,3}|\b[0-9a-f]{32,}\b","[redacted]",line)
    return line.strip()[:540]


PREFIX=re.compile(r"^\[(\d\d):(\d\d):(\d\d)\] \[[^\]]+/(INFO|WARN|ERROR|FATAL|DEBUG)\]:\s*(.*)")
STACK=re.compile(r"^\s*(?:at [\w.$/]+|Caused by:|Suppressed:|\.\.\. \d+ more|[\w.$]+(?:Exception|Error)\b)")
RATE=re.compile(r"(?i)net\.rate_control|rate[ _-]?limit|control.{0,32}limit=|too many (?:control |movement )?packets")

def diagnostics(session,start,end):
    date=datetime.fromtimestamp(session.meta["started_ms"]/1000).replace(hour=0,minute=0,second=0,microsecond=0)
    last=None
    current=None
    count=0
    try:
        with (session.root/"client.log").open(encoding="utf-8",errors="replace") as f:
            for raw in f:
                m=PREFIX.match(raw)
                if m:
                    current=None
                    h,mi,s,level,text=m.groups()
                    when=date+timedelta(hours=int(h),minutes=int(mi),seconds=int(s))
                    if last and last-when>timedelta(hours=12):
                        date+=timedelta(days=1)
                        when+=timedelta(days=1)
                    last=when
                    ms=round(when.timestamp()*1000)
                    if not (ms<=end and ms+999>=start): continue
                    if level not in ("WARN","ERROR","FATAL") and not RATE.search(text): continue
                    message=sanitize(text)
                    if not message: continue
                    current={"ms":ms,"precision_ms":1000,"level":level,"message":message,"stack":[]}
                    yield current
                    count+=1
                    if count>=150: break
                elif current and len(current["stack"])<45 and STACK.match(raw):
                    t=sanitize(raw)
                    if t: current["stack"].append(t)
    except FileNotFoundError: pass


def window(session,start,end,stream):
    """Keep the exact time window, plus small metadata for its two adjacent records.
    A frame may span the boundary. Check the sequence before reporting a truncated stream.
    """
    seq="tick" if stream=="ticks" else "seq"
    data=between(session,start-6000,end+6000,stream)
    rows=[r for r in data if start<=r["ms"]<=end]
    left=next((r for r in reversed(data) if r["ms"]<start),None)
    right=next((r for r in data if r["ms"]>end),None)
    def edge(r):
        return {k:r[k] for k in ("tick","seq","world","ms","monoNs","dtMs","maxFrameMs","paused","held") if k in r} if r else None
    before=bool(rows and (rows[0]["ms"]==start or left and left[seq]+1==rows[0][seq]))
    after=bool(rows and (rows[-1]["ms"]==end or right and right[seq]==rows[-1][seq]+1))
    return rows,dict(before=edge(left),after=edge(right),covers_start=before,covers_end=after)


def incident(session,mark,out=None):
    anchor=mark["ms"]
    start,end=anchor-10000,anchor+5000
    rid=mark.get("markId") or f"tick-{mark['tick']}-{anchor}"
    check(re.fullmatch("[0-9a-f]{32}|tick-[0-9]+-[0-9]+",rid),"标记 ID 异常")
    if not out:
        folder=clean(session.root/"incidents")
        folder.mkdir(exist_ok=True)
        out=folder/(rid+".zip")
    out=clean(out)
    check(out.suffix.lower()==".zip" and not out.exists() and out.parent.is_dir(),"请使用全新的 ZIP 文件路径")
    rows,cb=window(session,start,end,"ticks")
    server,sb=window(session,start,end,"server")
    nearest=min(rows,key=lambda r:abs(r["ms"]-anchor)) if rows else None
    gaps=sum(max(0,b["tick"]-a["tick"]-1) for a,b in zip(rows,rows[1:]))
    prev=rows[0]["ms"]-anchor if rows else None
    post=rows[-1]["ms"]-anchor if rows else None
    sstats=server_stats(rows,server)
    errs=[]
    if not cb["covers_start"]: errs.append("pre-window-incomplete")
    if not cb["covers_end"]: errs.append("post-window-incomplete")
    if gaps: errs.append("client-record-gap")
    if not server: errs.append("no-independent-server-stream")
    elif sstats["missing_records"] or sstats["missing_active_ticks"]: errs.append("server-record-gap")
    elif not sb["covers_start"] or not sb["covers_end"]: errs.append("server-window-incomplete")
    capture=mark.get("capture","not-requested")
    png=None
    if capture=="requested":
        p=clean(session.root/"screenshots"/(rid+".png"))
        if p.is_file() and 8<p.stat().st_size<=48*1024*1024 and p.read_bytes()[:8]==b"\x89PNG\r\n\x1a\n":
            png=p
            capture="game.png"
        else:
            capture="unavailable"
            errs.append("screenshot-missing")
    logs=list(diagnostics(session,start,end))
    alerts=[a for a in records(session,"alerts") if start<=a["ms"]<=end]
    related=[]
    for e in events_for(session):
        if start<=e["ms"]<=end and e["kind"] in ("transfer","mark","hold","resume","world-ready","hud","vehicle-request"):
            e["note"]=sanitize(e["note"])
            related.append(e)
    summary=dict(schema=1,id=rid,type=mark.get("type","manual"),note=sanitize(mark.get("note","")),ms=anchor,
        tick=mark["tick"],window_ms=[start,end],observed_relative_ms=[prev,post],samples=len(rows),
        missing_ticks=gaps,server=sstats,at_marker=snapshot(nearest) if nearest else None,
        capture=capture,issues=errs,complete=not errs,alerts=len(alerts),log_entries=len(logs),boundaries={"client":cb,"server":sb},
        note_on_timing="Anchor is wall-clock ms. Streams share JVM monoNs. Log timestamps have 1 s precision. Coincidence does not establish cause.")
    def lines(data): return "".join(json.dumps(d,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n" for d in data)
    tmp=out.with_name(out.name+"."+secrets.token_hex(6)+".part")
    try:
        with zipfile.ZipFile(tmp,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            for name,data in [("summary",summary),("environment",environment(session)),("log",logs),("alerts",alerts),("events",related)]:
                z.writestr(name+".json",json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
            z.writestr("client.jsonl",lines(map(public,rows)))
            z.writestr("server.jsonl",lines(map(public,server)))
            if png: z.write(png,"game.png")
        tmp.rename(out)
    finally:
        tmp.unlink(missing_ok=True)
    return {k:summary[k] for k in ("id","ms","tick","type","samples","capture","complete","issues")} | {"file":out.name}


def export(session,selector,out):
    markers=[e for e in events_for(session) if e["kind"]=="mark"]
    if selector!="last":
        markers=[e for e in [*markers,*records(session,"alerts")] if selector in (str(e["tick"]),e.get("markId"),e.get("note"))]
    check(markers,"找不到标记，先检查 events / incidents")
    return incident(session,markers[-1],out)|{"path":str(out.resolve())}
