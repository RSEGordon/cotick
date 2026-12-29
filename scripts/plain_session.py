"""Session state and Windows handoff for script-only sessions. No OS-wide input or cursor operations."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

from control import now_ms, complete_lines, tail
import plain_launch as launch
from runtime import ROOT, check, clean, jsonfile
import winlocal
import quiet

MARKER=launch.PLAIN
ZERO={"matched":False,"foreground":False,"visible":False,"minimized":False,"cursorScope":"unavailable"}


def put(path,obj):
    target=clean(path)
    temp=target.with_name("."+target.name+"."+secrets.token_hex(6))
    try:
        with temp.open("x",encoding="utf8") as f:
            json.dump(obj,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
        for attempt in range(12):
            try:os.replace(temp,target);return
            except PermissionError:
                if attempt==11:raise
                time.sleep(.015)
    finally:temp.unlink(missing_ok=True)


def append(path,obj):
    data=json.dumps(obj,allow_nan=False,separators=(",",":"),ensure_ascii=False).encode("utf8")+b"\n"
    with clean(path).open("ab") as f:f.write(data)


def records(path):
    try:
        with clean(path).open("rb") as f:
            for line in f:
                if len(line)<131072:yield from complete_lines(line)
    except FileNotFoundError:return


def init(run,meta,attached=False,private=False):
    root=clean(run)
    game=clean(meta["game"])
    check(root!=game and game not in root.parents and ROOT not in (root,*root.parents),"记录目录须独立于客户端与工具")
    if attached:
        check(root not in game.parents,"现有客户端与记录目录不能嵌套")
        root.mkdir(parents=True)
    else:
        check(game==root/"game" and game.is_dir(),"独立实例路径不符")
    token=secrets.token_hex(16)
    (root/MARKER).write_text(token,encoding="ascii")
    if not attached:
        with (game/MARKER).open("x",encoding="ascii") as f:f.write(token)
    meta.update(mode="attached" if attached else "private" if private else "plain",
                session=token,run=str(root),phase="OBSERVE" if attached else "READY",born_ms=now_ms())
    put(root/"plain.json",meta)
    s=Plain(root)
    s.event("attached" if attached else "prepared")
    return s


class Plain:
    def __init__(self,root):
        self.root=clean(root)
        self.file=clean(self.root/"plain.json")
        self.token=clean(self.root/MARKER).read_text(encoding="ascii")
        self.refresh()
        self.game=clean(self.meta['game'])
        self.attached=self.meta["mode"]=="attached"
        self.private=self.meta["mode"]=="private"
        check(self.game!=self.root and self.game not in self.root.parents,"记录目录位于游戏内")
        if not self.attached:
            check(self.game==self.root/'game' and clean(self.game/MARKER).read_text(encoding="ascii")==self.token,
                  "试验端身份不符")
        else:
            check(self.root not in self.game.parents,"只读客户端记录目录不符")

    def refresh(self):
        meta=jsonfile(self.file)
        check(re.fullmatch(r"[a-f0-9]{32}",self.token) and meta["session"]==self.token and
              Path(meta["run"])==self.root and meta["mode"] in ("plain","attached","private"),"会话或路径不匹配")
        if hasattr(self,"meta"):
            check(all(self.meta[k]==meta[k] for k in ("game","mode")),"目标已改变")
        self.meta=meta
        return self

    def save(self,**update):
        self.meta.update(update)
        put(self.file,self.meta)

    def event(self,kind,**fields):
        append(self.root/"events.jsonl",{"ms":now_ms(),"kind":kind,**fields})

    def live(self):return winlocal.live(self.meta)

    def window(self,discover=False):
        if not self.live():return dict(ZERO)
        h=self.meta.get("hwnd")
        if not h and discover:
            matches=launch.handles(self.meta["pid"],bool(self.meta.get("background")))
            if len(matches)==1:
                h=matches[0]
                self.save(hwnd=h)
        return winlocal.window(self.meta["pid"],h) if h else dict(ZERO)

    def observer(self):
        try:
            state=jsonfile(clean(self.root/"sensor.json"))
            if state.pop("session")==self.token and state["pid"]==self.meta["pid"]:
                state["online"]=state["running"] and -500<=now_ms()-state["ms"]<4000 and winlocal.live(state["worker"])
                return state
        except (OSError,KeyError,ValueError,TypeError):pass
        return {"online":False}

    def status(self):
        m=self.meta
        alive=self.live()
        ui=self.window()
        obs=self.observer()
        phase="CLOSED" if not alive and m.get("started_ms") else m["phase"]
        return {"mode":m["mode"],"phase":phase,"gameDir":m["game"],"minecraft":m.get("minecraft"),
                "pid":m.get("pid"),"alive":alive,"os":ui,"foregroundVerified":ui["foreground"],
                "cursorWarning":(self.private or not ui["foreground"]) and ui["cursorScope"]=="matches-game",
                "cursorGuard":m.get("cursor_guard",False),"traceRequested":bool(m.get("trace")),"seatRequested":m.get("seat"),
                "background":bool(m.get("background")),"mousePolicy":m.get("mouse_binding",{}).get("policy"),
                "quiet":quiet.status(self.game,obs.get("totals")) if m.get("quiet") and not self.attached else None,
                "backgroundLimit_s":m.get("idle"),"backgroundSince_ms":m.get("background_since"),
                "observer":obs, "loaded_mods":m.get("loaded_mods"),"coTickProbe":None if self.attached else bool(m.get("probe"))}

    def ensure_target(self):
        check(self.live(),"目标进程已退出或被替换")
        state=self.window(True)
        check(state["matched"] and (state["visible"] or (self.meta.get("background") and not self.attached)),
              "目标 GLFW 窗口已失效")
        if self.attached:
            p=winlocal.existing(self.game,self.meta['pid'])
            check(all(p[k]==self.meta[k] for k in ("pid","created","hwnd")),"已接入客户端身份变化")
        return self.meta["hwnd"],state

    def monitor(self):
        check(self.live() and self.meta["phase"]!="CLOSED","没有运行中的会话")
        state=self.observer()
        if state.get("online"):return state
        if state.get("worker") and winlocal.live(state["worker"]):
            raise ValueError("监测器进程仍在，请先检查它的心跳")
        cmd=[sys.executable,"-B","-X","utf8",str(ROOT/"scripts/plain_monitor.py"),str(self.root)]
        if self.private:
            import plain_smoke
            with clean(self.root/"monitor.log").open("ab") as log:
                proc=plain_smoke.PrivateChild(self.meta["desktop"],cmd,self.root,None,log)
        else:
            proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        end=time.monotonic()+6
        while proc.poll() is None and time.monotonic()<end:
            state=self.observer()
            if state.get("online"):return state
            time.sleep(.08)
        raise ValueError("监测器未就绪，请检查目录权限和状态，可用 plain monitor 重连")

    def launch(self,timeout=90):
        check(not self.attached and self.meta["phase"]=="READY","仅新建实例可启动")
        proc=launch.start(self.meta)
        background=self.meta.get("background")
        self.save(phase="TEST" if self.private else "OBSERVE" if background else "USER",
                  started_ms=now_ms(),background_since=now_ms() if background else None)
        self.event("started")
        monitor_error=None
        try:self.monitor()
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            if not (background or self.private):raise
            monitor_error=exc
        end=time.monotonic()+timeout
        while proc.poll() is None and time.monotonic()<end:
            if self.window(True)["matched"]:
                if monitor_error:
                    self.stop()
                    raise ValueError("监测器未就绪，已请求关闭这次独立测试") from monitor_error
                return proc
            time.sleep(.2)
        if proc.poll() is not None:self.save(phase="CLOSED",exit_code=proc.returncode)
        raise ValueError("未找到匹配的游戏窗口，请检查本局的 game/client.log 和 plain status")

    def grant(self,enabled):
        check(not self.attached and not self.private and self.meta.get("background")
              and self.meta.get("mouse_binding",{}).get("policy")=="live","不是可切换的专用常驻窗口")
        path=clean(self.game/(".cotick-user-"+self.token))
        if enabled:
            check(self.meta["phase"]=="USER" and self.live() and winlocal.on_input_desktop(self.meta["hwnd"]),
                  "窗口不在当前输入桌面，未开放鼠标捕获")
            if not path.exists():
                with path.open("xb") as f:f.write(b"user")
        else:
            path.unlink(missing_ok=True)

    def take(self):
        check(not self.private and self.meta["phase"]!="CLOSED","后台自动测试不能直接切换桌面，请用其关闭后的世界副本")
        if self.meta["phase"]=="READY":self.launch()
        h,state=self.ensure_target()
        background=self.meta.get("background") and not self.attached
        if background:
            check(winlocal.on_input_desktop(h),"目标窗口不在当前输入桌面，不切换系统桌面")
        if self.meta["phase"]!="USER":
            self.save(phase="USER",background_since=None)
            self.event("take")
        if background:
            try:
                self.grant(True)
                if not state["visible"]:
                    winlocal.ui.ShowWindowAsync(h,5)
                    deadline=time.monotonic()+2
                    while time.monotonic()<deadline and not self.window()["visible"]:time.sleep(.04)
                    h,state=self.ensure_target()
                    check(state["visible"],"未能显示本局窗口，已撤回接手授权")
            except (OSError,ValueError):
                self.grant(False)
                self.save(phase="OBSERVE",background_since=now_ms())
                self.event("take-failed")
                raise
        if not state["foreground"]:
            if state["minimized"]:
                winlocal.ui.ShowWindowAsync(h,9)
                time.sleep(.18)
            h,state=self.ensure_target()
            if not state["foreground"]:
                winlocal.ui.SetForegroundWindow(h)
                time.sleep(.25)
        result=self.status()
        result["verified"]=result["foregroundVerified"] and result["observer"]["online"]
        if not result["foregroundVerified"]:result["hint"]="Windows 未确认前台，请点一下该窗口。控制权仍归用户"
        return result

    def back(self,released):
        check(released and self.meta["phase"]=="USER" and not self.private,"仅在用户明确交还后使用 back --released")
        if not self.attached and self.live():
            h,state=self.ensure_target()
            if self.meta.get("background"):
                self.grant(False)
                winlocal.ui.ShowWindowAsync(h,0)
                end=time.monotonic()+2
                while time.monotonic()<end and self.window()["visible"]:time.sleep(.05)
            elif not state["minimized"]:
                winlocal.ui.ShowWindowAsync(h,6)
                end=time.monotonic()+2
                while time.monotonic()<end and not self.window()["minimized"]:time.sleep(.05)
        self.save(phase="OBSERVE",background_since=now_ms() if self.meta.get("background") else None)
        self.event("back")
        out=self.status()
        away=self.attached or not out["alive"] or (
            not out["os"]["visible"] if self.meta.get("background") else out["os"]["minimized"])
        out["verified"]=self.attached or not out["alive"] or (out["os"]["matched"] and away and not out["cursorWarning"])
        return out

    def stop(self,timeout=60):
        if self.attached:
            self.save(phase="CLOSED")
            self.event("detached")
        elif not self.live():
            self.save(phase="CLOSED")
        else:
            check(self.meta["phase"] in ("TEST","OBSERVE"),"用户操作期间禁止关闭游戏，先等明确交还")
            h,_=self.ensure_target()
            post=winlocal.ui.PostMessageW
            post.argtypes=(wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
            check(post(h,0x10,0,0),"窗口未接受关闭请求")
            end=time.monotonic()+timeout
            while self.live() and time.monotonic()<end:time.sleep(.2)
            check(not self.live(),"游戏暂未正常退出，不强制结束进程")
            self.save(phase="CLOSED")
        end=time.monotonic()+5
        while self.observer().get("online") and time.monotonic()<end:time.sleep(.15)
        out=self.status()
        out["detachedOnly"]=self.attached
        out["verified"]=not out["observer"].get("online") and (self.attached or not out["alive"])
        if not self.attached and self.meta["scene"]!="menu" and self.meta.get("started_ms"):
            logs=tail(self.game/"logs/latest.log",524288)
            out["saved"]=logs.rfind(b"All dimensions are saved")>logs.rfind(b"Stopping server")>=0
            out["verified"] &= out["saved"]
        return out
