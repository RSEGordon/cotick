"""Automatic desktop tests with per-process GLFW mouse protection and caller-side clip auditing."""
from __future__ import annotations
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

sys.dont_write_bytecode=True
from plain_session import Plain,put
import plain_replay
from runtime import check,jsonfile,clean
import winlocal
import window_guard
import quiet


def require_windows():
    try:
        import win32api,win32service,win32gui,win32process,win32event,win32con
    except ImportError:
        raise ValueError("独立桌面测试需要 pywin32。无需安装游戏 Mod，其他 plain 命令也不依赖 pywin32") from None


class PrivateChild:
    """pywin32 preserves lpDesktop, including for the JVM. No fallback to the input desktop."""
    def __init__(self,desktop,cmd,cwd,env,log):
        import msvcrt,win32process as wp,win32con as k
        assert_desktop(desktop)
        si=wp.STARTUPINFO()
        si.lpDesktop=desktop
        si.dwFlags=k.STARTF_USESTDHANDLES
        with open(os.devnull,"rb") as null:
            si.hStdInput=msvcrt.get_osfhandle(null.fileno())
            si.hStdOutput=si.hStdError=msvcrt.get_osfhandle(log.fileno())
            handles=(si.hStdInput,si.hStdOutput)
            old=[os.get_handle_inheritable(h) for h in handles]
            try:
                for h in handles:os.set_handle_inheritable(h,True)
                self.process,thread,self.pid,_=wp.CreateProcess(None,subprocess.list2cmdline(cmd),None,None,True,
                    subprocess.CREATE_NO_WINDOW,env,str(cwd),si)
            finally:
                for h,enabled in zip(handles,old):os.set_handle_inheritable(h,enabled)

    def poll(self):
        import win32process as wp,win32event
        return wp.GetExitCodeProcess(self.process) if win32event.WaitForSingleObject(self.process,0)==0 else None

    def wait(self,timeout):
        import win32event
        if win32event.WaitForSingleObject(self.process,int(timeout*1000))!=0:
            raise subprocess.TimeoutExpired("CoTick test client",timeout)
        return self.poll()


def smoke(a):
    import plain
    require_windows()
    import win32service as ws,win32process as wp,win32event
    check(0<=a.walk<=8,"--walk 仅接受 0–8 秒")
    check(a.replay or (a.from_tick is None and a.ticks==160),"--from-tick 与 --ticks 仅供重演使用")
    plan=plain_replay.plan(a) if a.replay else None
    for output in (a.html,a.csv):
        if output:check(not clean(output).exists() and clean(a.run)/'game' not in clean(output).parents,"使用游戏外的新报告路径")
    name="CoTickPlain"+secrets.token_hex(10)
    try:desk=ws.CreateDesktop(name,0,0x1ff,None)
    except Exception:raise ValueError("不能创建独立桌面，未启动游戏") from None
    s=plain.prepare(a,private=True)
    check(not plan or plan["minecraft"]==s.meta["minecraft"],"重演需要相同游戏版本")
    bindings=plain_replay.prepare_bindings(s,plan)
    s.save(desktop=name,replay=plan,replayBindings=bindings)
    si=wp.STARTUPINFO()
    si.lpDesktop=name
    cmd=subprocess.list2cmdline([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),str(s.root),name,str(a.walk)])
    audit=window_guard.DesktopAudit()
    audit.sample()
    try:
        proc,thread,_,_=wp.CreateProcess(None,cmd,None,None,False,subprocess.CREATE_NO_WINDOW,None,str(s.root),si)
    except Exception:raise ValueError("独立桌面未启动，不会退回当前桌面") from None
    deadline=time.monotonic()+320
    while True:
        signal=win32event.WaitForSingleObject(proc,15)
        audit.sample()
        if signal==0:break
        check(signal==258 and time.monotonic()<deadline,"测试超时，请检查本局状态。未强制退出客户端")
    code=wp.GetExitCodeProcess(proc)
    path=clean(s.root/"smoke.json")
    check(path.is_file(),f"测试进程结束，未收到报告。退出码 {code}")
    value=jsonfile(path)
    value["quiet"]=quiet.status(s.game,s.observer().get("totals"))
    value["report"]=plain.report(s.refresh(),a.html,a.csv)
    value["mouse"]={**window_guard.evidence(s.game),"desktop":audit.report(),
                    "binding":s.meta.get("mouse_binding",{}).get("lwjgl")}
    value["verified"] &= bool(value["quiet"]["verified"] and value["mouse"]["loaded"] and value["mouse"]["desktop"]["clear"]
                              and not value["report"]["totals"].get("private-cursor-abort"))
    if a.trace:
        rows=value["report"].get("trace",{})
        value["verified"] &= bool(rows.get("player"))
        if a.seat:value["verified"] &= bool(rows.get("vehicle"))
        if a.walk and not a.seat:value["verified"] &= rows.get("player",{}).get("net_blocks",0)>0
        if a.walk and s.meta["minecraft"]!="1.21.1":
            value["verified"] &= rows.get("player",{}).get("action_ticks",{}).get("forward",0)>0
        if a.replay:
            value["replayBindings"]=bindings
            value["verified"] &= value["report"]["replay"]["observedActiveSpan"]>0 and not value["report"]["replay"]["missingActions"]
            value["actionsMatched"]=value["report"]["replay"]["sameActions"]
    put(path,{k:v for k,v in value.items() if k!="report"})
    return value


def assert_desktop(name):
    import win32service as ws,win32con,win32api
    here=ws.GetThreadDesktop(win32api.GetCurrentThreadId())
    active=ws.OpenInputDesktop(0,False,0x1ff)
    check(re.fullmatch(r"CoTickPlain[a-f0-9]{20}",name) and
          ws.GetUserObjectInformation(here,win32con.UOI_NAME)==name and
          ws.GetUserObjectInformation(active,win32con.UOI_NAME)!=name,"独立桌面校验失败")
    return here,active


def target(s,name):
    import win32process,win32gui
    here,active=assert_desktop(name)
    s.refresh()
    check(s.private and s.meta.get("desktop")==name and s.meta["phase"]=="TEST","仅操作本轮后台自动测试")
    h,state=s.ensure_target()
    check(state["cursorScope"]!="matches-game","测试窗口限制光标，已中止模拟输入")
    check(h in [int(x) for x in here.EnumDesktopWindows()] and h not in [int(x) for x in active.EnumDesktopWindows()]
          and win32process.GetWindowThreadProcessId(h)[1]==s.meta["pid"] and win32gui.GetClassName(h)=="GLFW30",
          "窗口不属于独立测试桌面")
    return h


def key(s,name,vk,down):
    import win32api as api,win32gui as ui,win32con as k
    check(vk in (k.VK_F2,k.VK_F3,ord("L"),*plain_replay.VKEYS.values()),"未支持的自动按键")
    scan=api.MapVirtualKey(vk,0)
    ui.PostMessage(target(s,name),k.WM_KEYDOWN if down else k.WM_KEYUP,vk,1|(scan<<16)|(0 if down else (3<<30)))


def wait_for(s,signals,timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        state=s.observer()
        check(not state.get("totals",{}).get("private-cursor-abort"),"检测到独立桌面限制鼠标，已请求结束此局")
        check(s.live() and state.get("online"),"测试端或监测器已退出")
        if all(state.get("totals",{}).get(k,0)>0 for k in signals):return True
        time.sleep(.25)
    return False


def worker(s,name,walk):
    import win32con as k
    check(s.private and s.meta["desktop"]==name and 0<=walk<=8,"会话不匹配")
    assert_desktop(name)
    out={"verified":False,"minecraft":s.meta["minecraft"],"privateDesktop":True,"joined":False,
         "coTickProbe":bool(s.meta.get("probe")),"loaded_mods":s.meta["loaded_mods"],"walkRequested_s":walk}
    proc=None
    try:
        proc=s.launch()
        check(wait_for(s,["joined"],120),"等待进入世界超时")
        out["joined"]=True
        time.sleep(2)
        for vk,down in [(k.VK_F2,True),(k.VK_F2,False),(k.VK_F3,True),(ord("L"),True),(ord("L"),False),(k.VK_F3,False)]:
            key(s,name,vk,down)
            time.sleep(.16)
        if s.meta.get("replay"):
            s.event("replay-start")
            plain_replay.play(s.meta["replay"],lambda vk,down:key(s,name,vk,down))
            s.event("replay-end")
        if walk:
            key(s,name,ord("W"),True)
            s.event("walk-start")
            try:time.sleep(walk)
            finally:
                key(s,name,ord("W"),False)
                s.event("walk-end")
        wait_for(s,["screenshot","profile"],26)
        out["screenshot"]=any(x.stat().st_size>1024 for x in (s.game/"screenshots").glob("*.png"))
        out["performanceCapture"]=s.observer().get("totals",{}).get("profile",0)>0
    except Exception as e:
        out["error"]=str(e) if isinstance(e,ValueError) else type(e).__name__
    finally:
        try:
            if s.live():assert_desktop(name)
            result=s.stop()
            out["saved"]=result.get("saved",False)
            if proc is not None:out["exitCode"]=proc.wait(timeout=10)
            out["verified"]=bool(result["verified"] and out.get("exitCode")==0 and out["joined"] and
                                 out.get("performanceCapture") and out.get("screenshot") and not out.get("error"))
        except Exception as e:
            out["closeError"]=str(e) if isinstance(e,ValueError) else type(e).__name__
        put(s.root/"smoke.json",out)
    return 0 if out["verified"] else 3


if __name__=="__main__":
    sys.exit(worker(Plain(sys.argv[1]),sys.argv[2],float(sys.argv[3])))
