"""One disposable, read-only observer per running lab. It never sends game commands."""
from __future__ import annotations
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import traceback
sys.dont_write_bytecode=True
from control import Session,complete_lines,now_ms
from observe import Cursor,events_for
from incidents import RATE,PREFIX,incident,records,sanitize
from runtime import check,save


def launch(session,wait=True):
    state=session.observer()
    if state["online"] or not session.live(): return state
    with (session.bus/"observer.log").open("ab") as log:
        process=subprocess.Popen([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),str(session.root)],
            cwd=session.root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
    if wait:
        end=time.monotonic()+4
        while time.monotonic()<end:
            state=session.observer()
            if state["online"] or process.poll() is not None: break
            time.sleep(.04)
    return state


class Reader:
    def __init__(self,s,kind):
        self.s=s
        self.kind=kind
        self.last=""
        self.cursor=None

    def rows(self):
        for p in self.s.parts(self.kind):
            if p.name<self.last: continue
            if p.name!=self.last:
                self.last=p.name
                self.cursor=Cursor(p,False)
            while True:
                before=self.cursor.offset
                _,lines=self.cursor.poll()
                for raw in lines:
                    for r in complete_lines(raw+b"\n"):
                        if self.s.valid(r): yield r
                if self.cursor.offset-before < 1048576: break


class Observer:
    def __init__(self,session):
        self.s=session
        self.begin=now_ms()
        self.clients=Reader(session,"ticks")
        self.servers=Reader(session,"server")
        self.log=Cursor(session.root/"client.log",False)
        self.gap=session.meta.get("gap_ms",200)
        self.id={"session":session.token,"pid":session.meta["pid"]}
        self.done={i["id"] for i in records(session,"incidents")}
        previous=list(records(session,"alerts"))
        self.pending={a["markId"]:a for a in previous if a.get("archive") and a["markId"] not in self.done}
        self.auto=sum(bool(a.get("archive")) for a in previous)
        self.last_auto=max([a["ms"] for a in previous if a.get("archive")]+[0])
        self.last={a["type"]:a["ms"] for a in previous}
        self.health=dict(**self.id,observerPid=os.getpid(),armed_ms=self.begin,alerts=len(previous),
            lastType=previous[-1]["type"] if previous else "",client_rows=0,server_rows=0,
            first_user_ms=None,first_user_read_ms=None,last_client_ms=None,last_server_ms=None,
            client_tick=0,server_seq=0,incidents=len(self.done),failures=0)
        self.row=None
        self.previous_server=None
        self.last_beat=0
        self.in_game=False
        self.recover=bool(session.observer().get("armed_ms"))
        self.at_start=True
        self.missed=False
        self.freeze=None
        self.saved_holds={(r["epoch"],r["start_ms"]) for r in records(session,"holds")}

    def save_hold(self):
        if self.freeze is None: return
        d=self.freeze
        identity=(d["epoch"],d["start_ms"])
        if identity not in self.saved_holds:
            self.append("holds",d)
            self.saved_holds.add(identity)
        self.health["last_hold"]=d
        self.freeze=None

    def held_pose(self,r):
        if not r.get("held"):
            self.save_hold()
            self.health.pop("hold",None)
            return
        origin=next((e for e in r.get("events",[]) if e.get("kind")=="hold"),None)
        if origin:
            self.freeze=None
            self.health.pop("hold",None)
            self.initial=origin.get("vehicle",origin.get("player",{})).get("pos")
        server=r.get("server",{})
        if not (r.get("paused") and server.get("paused") and -500<=r["ms"]-server["ms"]<2000): return
        c=r.get("vehicle",r.get("player",{})).get("pos")
        s=server.get("vehicle",server.get("player",{})).get("pos")
        if not c or not s: return
        if self.freeze is None:
            self.freeze=dict(start_ms=r["ms"],epoch=r["epoch"],client_start=c,server_start=s,
                at_return=getattr(self,"initial",None) or c,server_tick=server["tick"],duration_ms=0,rows=0,
                max_client_drift=0,max_server_drift=0,max_return_drift=0,tick_advanced=False,stable=False)
        d=self.freeze
        d.update(rows=d["rows"]+1,duration_ms=r["ms"]-d["start_ms"],
            tick_advanced=d["tick_advanced"] or d["server_tick"]!=server["tick"],
            max_return_drift=round(max(d["max_return_drift"],math.dist(c,d["at_return"])),6),
            max_client_drift=round(max(d["max_client_drift"],math.dist(c,d["client_start"])),6),
            max_server_drift=round(max(d["max_server_drift"],math.dist(s,d["server_start"])),6))
        drift=d["tick_advanced"] or max(d["max_client_drift"],d["max_server_drift"])>.001
        d["stable"]=d["duration_ms"]>=500 and not drift
        self.health["hold"]=d
        if drift and not (self.recover and self.at_start):
            self.alert("hold-drift",r["ms"],r["tick"],"Paused entity moved or integrated server advanced")

    def heartbeat(self,final=False,force=False):
        now=now_ms()
        if not final and not force and 0<=now-self.last_beat<350: return
        self.health.update(ms=now,running=not final,pending=len(self.pending))
        tmp=self.s.bus/("observer-"+str(os.getpid())+".tmp")
        save(tmp,self.health)
        try:
            tmp.replace(self.s.bus/"observer.json")
            self.last_beat=now
        except PermissionError:
            tmp.unlink(missing_ok=True)

    def append(self,name,event):
        with (self.s.bus/(name+".jsonl")).open("a",encoding="utf-8") as f:
            f.write(json.dumps(self.id|event,ensure_ascii=False,separators=(",",":"))+"\n")

    def alert(self,kind,ms,tick,detail,precision=1):
        if ms-self.last.get(kind,0)<3000: return
        self.last[kind]=ms
        package=ms-self.last_auto>=5000 and self.auto<32
        if package:
            self.last_auto=ms
            self.auto+=1
        item=dict(type=kind,ms=ms,tick=tick,note=detail,markId=secrets.token_hex(16),
                  archive=package,precision_ms=precision,capture="not-requested")
        self.append("alerts",item)
        self.health["alerts"]+=1
        self.health["lastType"]=kind
        if package: self.pending[item["markId"]]=item

    def sample(self,r):
        h=self.health
        tick,ms=r["tick"],r["ms"]
        prev=self.row
        self.row=r
        self.held_pose(r)
        h.update(client_rows=h["client_rows"]+1,last_client_ms=ms,client_tick=tick,mode=r["mode"])
        if r["mode"]=="USER" and (not prev or prev["mode"]!="USER"):
            if h["first_user_ms"] is None:
                h.update(first_user_ms=ms,first_user_read_ms=now_ms())
            transfer=next((e for e in r.get("events",[]) if e["kind"]=="transfer" and e["mode"]=="USER"),None)
            h.update(handoff_ms=ms,handoff_read_ms=now_ms(),handoff_tick=tick,
                transfer_to_read_ms=now_ms()-(transfer or r)["ms"])
        for e in r.get("events",[]):
            if e["kind"]=="mark" and e.get("markId") and e["markId"] not in self.done:
                self.pending[e["markId"]]=e
        if self.recover and self.at_start: return
        if prev and tick!=prev["tick"]+1:
            self.alert("telemetry-gap",ms,tick,f"Client sequence jump {prev['tick']} to {tick}")
        if r.get("cursorLocked") and not r.get("captureAllowed",True):
            self.alert("cursor-lock",ms,tick,"Cursor mode is restricted while capture is disallowed")
        if r.get("ready") and prev and prev.get("ready") and not r.get("paused") and not r.get("held"):
            dt,frame=r.get("dtMs",0),r.get("maxFrameMs",0)
            if dt>=self.gap: self.alert("client-gap",ms,tick,f"Client tick interval {dt:.1f} ms")
            if frame>=self.gap: self.alert("frame-gap",ms,tick,f"Frame interval {frame:.1f} ms")
            server=r.get("server")
            if server and ms-server["ms"]>=max(500,self.gap*2) and not server.get("paused"):
                self.alert("server-stale",ms,tick,f"Latest server data is {ms-server['ms']} ms old")
        self.in_game=bool(r.get("player"))

    def server(self,r):
        h=self.health
        h.update(server_rows=h["server_rows"]+1,last_server_ms=r["ms"],server_seq=r["seq"])
        prev=self.previous_server
        self.previous_server=r
        if not prev or not self.row or self.recover and self.at_start: return
        if r["seq"]!=prev["seq"]+1:
            self.alert("telemetry-gap",r["ms"],self.row["tick"],f"Server sequence jump {prev['seq']} to {r['seq']}")
        if (self.row.get("ready") and r["world"]==prev["world"] and not prev["paused"] and not r["paused"]
            and r.get("dtMs",0)>=self.gap):
            self.alert("server-gap",r["ms"],self.row["tick"],f"Server tick {r['tick']} interval {r['dtMs']:.1f} ms")

    def flush(self,final=False):
        for key,e in list(self.pending.items()):
            if not final and (self.health["last_client_ms"] or 0)<e["ms"]+5200: continue
            if (not final and self.health["last_server_ms"] and self.health["last_server_ms"]<=e["ms"]+5000
                and now_ms()<e["ms"]+7200): continue
            try:
                if (self.s.root/"incidents"/(key+".zip")).exists():
                    self.done.add(key)
                else:
                    saved=incident(self.s,e)
                    self.append("incidents",saved)
                    self.done.add(key)
                self.health["incidents"]=len(self.done)
            except Exception:
                self.health["failures"]+=1
                traceback.print_exc()
            self.pending.pop(key,None)

    def cycle(self,final=False):
        for r in self.clients.rows(): self.sample(r)
        for r in self.servers.rows(): self.server(r)
        _,lines=self.log.poll()
        if self.in_game and self.row and not (self.recover and self.at_start):
            for raw in lines:
                text=raw.decode("utf-8","replace")
                m=PREFIX.match(text)
                if not m: continue
                msg=sanitize(m[5])
                if not msg or "Failed to retrieve profile key pair" in msg: continue
                kind="rate-limit" if RATE.search(msg) else "log-error" if m[4] in ("ERROR","FATAL") else None
                if kind: self.alert(kind,now_ms(),self.row["tick"],msg,1000)
        self.at_start=False
        if self.row and not final:
            age=now_ms()-self.row["ms"]
            if self.in_game and age>2500 and not self.missed:
                self.missed=True
                self.alert("telemetry-gap",now_ms(),self.row["tick"],f"No complete client row for {age} ms")
            if age<=2500: self.missed=False
        if final: self.save_hold()
        self.flush(final)
        self.heartbeat(final)

    def run(self):
        self.heartbeat(force=True)
        while self.s.live():
            self.cycle()
            time.sleep(.095)
        self.cycle(True)


def main(root):
    import msvcrt
    s=Session(root)
    with (s.bus/"observer.lock").open("a+b") as lock:
        lock.seek(0)
        try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: return
        Observer(s).run()


if __name__=="__main__": main(sys.argv[1])
