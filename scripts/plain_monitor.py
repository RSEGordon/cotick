"""Observe a single verified Java process without sending input or loading code into Minecraft."""
from __future__ import annotations
from collections import Counter
import csv
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
import re
import sys
import time
import zipfile

sys.dont_write_bytecode=True
import observe
import plain_profile
import plain_trace
from control import now_ms
from plain_session import Plain,append,put
from runtime import clean,check
import winlocal
import quiet


class Counters(c.Structure):
    _fields_=[("cb",wt.DWORD),("faults",wt.DWORD)]+[(k,c.c_size_t) for k in
            ("peak","rss","qp","q","np","n","pf","ppf")]


def process(pid):
    handle=winlocal.kernel.OpenProcess(0x1000|0x10,False,pid)
    if not handle:return None,None
    try:
        info=Counters()
        info.cb=c.sizeof(info)
        fn=c.windll.psapi.GetProcessMemoryInfo
        fn.argtypes=(wt.HANDLE,c.POINTER(Counters),wt.DWORD)
        rss=round(info.rss/1048576,1) if fn(handle,c.byref(info),info.cb) else None
        t=[wt.FILETIME() for _ in range(4)]
        sec=None
        if winlocal.kernel.GetProcessTimes(handle,*(c.byref(item) for item in t)):
            sec=sum((p.dwHighDateTime<<32)|p.dwLowDateTime for p in t[2:])/1e7
        return sec,rss
    finally:winlocal.kernel.CloseHandle(handle)


def classify(line,dedicated=False):
    # Never retain raw console lines, chat, personal locations, player names, IPs, or account data.
    if observe.CHAT.search(line) or observe.SENSITIVE.search(line):return None
    if dedicated and any(x in line for x in ("Failed to fetch user properties","Failed to request yggdrasil public key",
        "Failed to retrieve profile key pair","Failed to fetch Realms feature flags","Couldn't look up profile properties",
        "due to missing Services public key","Failed to verify authentication")):return "offline-auth"
    if "GLFW error" in line:return "glfw"
    if "Negative index in crash report handler" in line:return "report-index-error"
    if "Can't keep up" in line:return "behind"
    if "logged in with entity id" in line:return "joined"
    if "Starting integrated minecraft server" in line:return "server-start"
    if "All dimensions are saved" in line:return "saved"
    if "Saving and pausing game" in line:return "paused-save"
    if "Stopping server" in line:return "server-stop"
    if "OutOfMemoryError" in line:return "out-of-memory"
    if "/FATAL]" in line or "This crash report has been saved to" in line:return "fatal"
    if "/ERROR]" in line:return "error"
    if "/WARN]" in line:return "warn"
    return None


class Files:
    def __init__(self,folder,extension,skip=False):
        self.folder=clean(folder)
        self.extension=extension
        self.seen={}
        self.timestamp=None
        if skip:self.scan()

    def scan(self):
        try:
            stamp=self.folder.stat().st_mtime_ns
            if self.timestamp==stamp:return []
            self.timestamp=stamp
            if self.folder.resolve()!=self.folder:return []
            found={}
            for item in self.folder.glob("*."+self.extension):
                if item.is_file() and not item.is_symlink():
                    st=item.stat()
                    found[item]=st.st_ctime_ns,st.st_mtime_ns,st.st_size
            new=[f for f in found if f not in self.seen]
            self.seen=found
            return new
        except OSError:return []


def cursor_warning(view,private=False):
    return bool(view["matched"] and (private or not view["foreground"]) and view["cursorScope"]=="matches-game")


def abort_private(s,view):
    """Stop only the verified disposable guest, never touch the user's foreground application."""
    if not (s.private and not s.attached and s.meta.get("hwnd") and s.meta["phase"]=="TEST" and
            cursor_warning(view,True)):
        return False
    current=s.refresh().window()
    if not (s.live() and s.meta["phase"]=="TEST" and cursor_warning(current,True)):
        return False
    post=winlocal.ui.PostMessageW
    post.argtypes=(wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
    post(s.meta["hwnd"],0x10,0,0)
    return True


class CursorGuard:
    """Only a previously foreground, dedicated game may be minimized. No global cursor change."""
    def __init__(self):
        self.armed=False
        self.strikes=0

    def needs_minimize(self,view,other_process):
        if view["foreground"]:
            self.armed=True
        if not (self.armed and view["matched"] and view["visible"] and not view["foreground"] and
                not view["minimized"] and view["cursorScope"]=="matches-game" and other_process):
            self.strikes=0
            return False
        self.strikes+=1
        if self.strikes<3:return False
        self.armed=False
        self.strikes=0
        return True

    def update(self,s,view):
        if s.attached or s.private or not s.meta.get("cursor_guard") or s.meta["phase"]!="USER":return False
        def other():
            foreground=winlocal.ui.GetForegroundWindow()
            if not foreground:return False
            owner=wt.DWORD()
            winlocal.ui.GetWindowThreadProcessId(foreground,c.byref(owner))
            return owner.value not in (0,s.meta["pid"])
        if not self.needs_minimize(view,other()):return False
        current=s.refresh().window()
        if (s.meta["phase"]!="USER" or not current["matched"] or not current["visible"] or current["minimized"]
                or current["foreground"] or current["cursorScope"]!="matches-game" or not other()):return False
        # SW_SHOWMINNOACTIVE. Re-check the real effect in the next sample.
        return bool(winlocal.ui.ShowWindowAsync(s.meta["hwnd"],7))


def run(s):
    if s.private:
        import plain_smoke
        plain_smoke.assert_desktop(s.meta["desktop"])
    pid=s.meta["pid"]
    worker={"pid":os.getpid(),"created":winlocal.process_stamp(os.getpid())}
    running=winlocal.live(s.meta)
    check(running and s.meta["phase"]!="CLOSED","没有可观察的进程")
    state=s.observer()
    restart=bool(state.get("ms"))
    cursor=observe.Cursor(clean(s.game/"logs/latest.log"),skip_old=s.attached or restart)
    shots=Files(s.game/"screenshots","png",s.attached or restart)
    captures=Files(s.game/"debug/profiling","zip",s.attached or restart)
    pending={}
    t0=time.monotonic()
    last_cpu=None
    last_t=t0
    count=Counter(state.get("totals",{}))
    rows=state.get("samples",0)
    prev=None
    final=None
    path=s.root/"sensor.json"
    recent=[]
    motion={}
    guard=CursorGuard()
    nonce=s.meta.get("trace") if not s.attached else None
    def event(kind,**fields):
        count[kind]+=fields.get("count",1)
        s.event(kind,**fields)
        recent.append({"kind":kind,"ms":now_ms(),**fields})
        del recent[:-6]
    event("monitor-restart" if restart else "monitor-start")
    while True:
        start=time.monotonic()
        s.refresh()
        alive=s.live()
        if not alive:final="game-exit"
        elif s.meta["phase"]=="CLOSED":final="monitor-stop"
        elif start-t0>8*3600 and not s.meta.get("background"):final="monitor-limit"
        ui=s.window()
        if alive and not ui["matched"] and not s.meta.get("hwnd"):
            import plain_launch
            windows=plain_launch.handles(pid,bool(s.meta.get("background")))
            if len(windows)==1:ui=winlocal.window(pid,windows[0])
        if (alive and s.meta.get("background") and not s.attached and not s.private and s.meta["phase"]=="OBSERVE"
                and s.meta.get("background_since") and now_ms()-s.meta["background_since"]>=1000*s.meta["idle"]
                and not count["background-timeout"] and s.meta.get("hwnd") and ui["matched"] and not ui["visible"]):
            h,current=s.refresh().ensure_target()
            if s.meta["phase"]=="OBSERVE" and not current["visible"]:
                post=winlocal.ui.PostMessageW
                post.argtypes=(wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
                if post(h,0x10,0,0):event("background-timeout")
        flag=cursor_warning(ui,s.private)
        view=(ui["foreground"],ui["minimized"],flag)
        if prev and alive:
            if view[0]!=prev[0]:event("focused" if view[0] else "unfocused")
            if view[1]!=prev[1]:event("minimized" if view[1] else "restored")
        if flag and (not prev or not prev[2]):event("cursor-warning",private=s.private)
        if prev and prev[2] and not flag and ui["cursorScope"]=="desktop":event("cursor-restored")
        if flag and not count["private-cursor-abort"] and abort_private(s,ui):event("private-cursor-abort")
        if s.meta.get("hwnd") and guard.update(s,ui):event("cursor-minimize-request")
        prev=view
        rotated,lines=cursor.poll()
        if rotated:event("log-rotated")
        counts=Counter()
        if alive and s.meta.get("quiet") and not s.attached:
            muted=quiet.mute_process(pid)
            if muted:counts["audio-muted"]=muted
        batch=[]
        stamp=now_ms()
        for b in lines:
            if s.meta.get("quiet") and not s.attached:
                backend=quiet.device(b)
                if backend:counts["audio-"+backend]+=1
            line=b[:8192].decode("utf8","replace")
            if nonce and " CT-" in line:
                row=plain_trace.decode(line,nonce,stamp)
                if row:
                    actor=row["actor"]
                    batch.append(row)
                    motion[actor]=row
                    count[actor+"-samples"]+=1
                continue
            counts[classify(line,not s.attached)]+=1
        if batch:
            import json
            with clean(s.root/"motion.jsonl").open("ab") as f:
                f.write(b"".join(json.dumps(row,separators=(",",":"),allow_nan=False).encode()+b"\n" for row in batch))
            if "player" in motion and motion.get("vehicle",{}).get("tick",-1)<motion["player"]["tick"]-1:motion.pop("vehicle",None)
        for kind,n in counts.items():
            if kind:event(kind,count=n)
        if shots.scan():event("screenshot")
        for f in captures.scan():pending[f]=start
        for f,born in list(pending.items()):
            try:
                item=plain_profile.parse(f)
                number=count["profile"]+1
                check(number<=64,"profile-limit")
                put(s.root/f"profile-{number:03d}.json",item)
                event("profile",number=number)
            except (ValueError,OSError,zipfile.BadZipFile,RuntimeError,EOFError,csv.Error,OverflowError):
                if start-born<10 and not final:continue
                event("profile-unreadable")
            pending.pop(f)
        cpu,rss=process(pid) if alive else (None,None)
        pct=None
        if last_cpu is not None and cpu is not None and start>last_t:
            pct=round(100*max(0,cpu-last_cpu)/((start-last_t)*(os.cpu_count() or 1)),2)
        if start-last_t>2:event("gap",duration_ms=round((start-last_t)*1000))
        last_cpu,last_t=cpu,start
        sample={"ms":now_ms(),"rss_mib":rss,"cpu_pct":pct,"foreground":ui["foreground"],"minimized":ui["minimized"],
                "cursor_scope":ui["cursorScope"],"cursor_warning":flag,"warnings":counts["warn"],"errors":sum(counts[k] for k in ("error","fatal","glfw","out-of-memory","report-index-error"))}
        if alive:
            append(s.root/"samples.jsonl",sample)
            rows+=1
        if final:event(final)
        put(path,{"ms":now_ms(),"session":s.token,"pid":pid,"worker":worker,"running":not final,"samples":rows,
                  "totals":dict(count),"recent":recent,"sample":sample,"motion":motion})
        if final:break
        time.sleep(max(.05,(.1 if flag else .5)-(time.monotonic()-start)))


if __name__=="__main__":
    import msvcrt
    s=Plain(sys.argv[1])
    with clean(s.root/"sensor.lock").open("ab") as f:
        if not f.tell():f.write(b"1");f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:sys.exit(3)
        try:run(s)
        except Exception as exc:
            s.event("monitor-error",reason=type(exc).__name__)
            sys.exit(2)
