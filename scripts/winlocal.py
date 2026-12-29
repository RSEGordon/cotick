"""Windows process and window checks. No keyboard hooks, simulated clicks, or focus loops."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
import time
from runtime import MARKER, LEGACY_MARKER

if os.name == "nt":
    kernel = c.WinDLL("kernel32", use_last_error=True)
    ui = c.WinDLL("user32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    kernel.GetProcessTimes.argtypes = [wt.HANDLE] + [c.POINTER(wt.FILETIME)] * 4
    kernel.GetExitCodeProcess.argtypes = (wt.HANDLE, c.POINTER(wt.DWORD))
    ui.GetForegroundWindow.restype = wt.HWND
    ui.GetWindowThreadProcessId.argtypes = (wt.HWND, c.POINTER(wt.DWORD))
    ui.GetClassNameW.argtypes = (wt.HWND, wt.LPWSTR, c.c_int)
    ui.IsWindowVisible.argtypes = ui.IsIconic.argtypes = ui.SetForegroundWindow.argtypes = (wt.HWND,)
    ui.ShowWindowAsync.argtypes = (wt.HWND, c.c_int)
    ui.GetClipCursor.argtypes=(c.POINTER(wt.RECT),)
    ui.GetClientRect.argtypes=(wt.HWND,c.POINTER(wt.RECT))
    ui.ClientToScreen.argtypes=(wt.HWND,c.POINTER(wt.POINT))
    ui.GetSystemMetrics.argtypes=(c.c_int,)
    ui.OpenInputDesktop.argtypes=(wt.DWORD,wt.BOOL,wt.DWORD)
    ui.OpenInputDesktop.restype=wt.HANDLE
    ui.GetThreadDesktop.argtypes=(wt.DWORD,)
    ui.GetThreadDesktop.restype=wt.HANDLE
    ui.CloseDesktop.argtypes=(wt.HANDLE,)
    ui.GetUserObjectInformationW.argtypes=(wt.HANDLE,c.c_int,c.c_void_p,wt.DWORD,c.POINTER(wt.DWORD))


def on_input_desktop(hwnd):
    """Never authorize capture on a private desktop, even if its own focus APIs say active."""
    def name(h):
        data=c.create_unicode_buffer(512)
        n=wt.DWORD()
        return data.value if h and ui.GetUserObjectInformationW(h,2,data,c.sizeof(data),c.byref(n)) else None
    active=ui.OpenInputDesktop(0,False,1)
    if not active:return False
    try:
        desktop=name(active)
        owner=ui.GetWindowThreadProcessId(hwnd,None)
        return bool(desktop and owner and name(ui.GetThreadDesktop(owner))==desktop and
                    name(ui.GetThreadDesktop(kernel.GetCurrentThreadId()))==desktop)
    finally:
        ui.CloseDesktop(active)


def process_info(pid):
    if os.name != "nt" or not 0 < pid < 2**32:
        return None, None
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None, None
    try:
        times = [wt.FILETIME() for _ in range(4)]
        status = wt.DWORD()
        if not kernel.GetProcessTimes(handle, *(c.byref(v) for v in times)):
            return None, None
        if not kernel.GetExitCodeProcess(handle, c.byref(status)):
            return None, None
        return ((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime), status.value
    finally:
        kernel.CloseHandle(handle)


def process_stamp(pid):
    created, status = process_info(pid)
    return created if status == 259 else None


def live(meta):
    return bool(meta.get("created")) and process_stamp(meta["pid"]) == meta["created"]


def cursor_info(hwnd=None):
    """Use one physical-pixel coordinate system even when Python started DPI unaware."""
    setter = getattr(ui,"SetThreadDpiAwarenessContext",None)
    previous = None
    if setter:
        setter.argtypes = (c.c_void_p,)
        setter.restype = c.c_void_p
        previous = setter(-4)
    try:
        return _cursor_info(hwnd)
    finally:
        if previous:
            setter(previous)


def _cursor_info(hwnd):
    """Windows has no owner field on the clip rectangle. Never change the global clip."""
    clip=wt.RECT()
    if not ui.GetClipCursor(c.byref(clip)): return {"cursorScope":"unavailable"}
    left,top,width,height=(ui.GetSystemMetrics(i) for i in (76,77,78,79))
    info={"clip":[clip.left,clip.top,clip.right,clip.bottom],
          "desktop":[left,top,left+width,top+height]}
    def matches(x,y,w,h):
        return abs(clip.left-x)<=1 and abs(clip.top-y)<=1 and abs(clip.right-x-w)<=1 and abs(clip.bottom-y-h)<=1
    if matches(left,top,width,height): return dict(info,cursorScope="desktop")
    box=wt.RECT()
    origin=wt.POINT(0,0)
    if hwnd and ui.GetClientRect(hwnd,c.byref(box)) and ui.ClientToScreen(hwnd,c.byref(origin)):
        if matches(origin.x,origin.y,box.right-box.left,box.bottom-box.top):return dict(info,cursorScope="matches-game")
    return dict(info,cursorScope="other-bounds")


def cursor_scope(hwnd):
    return cursor_info(hwnd)["cursorScope"]


def window(pid, hwnd):
    owner = wt.DWORD()
    name = c.create_unicode_buffer(80)
    if hwnd:
        ui.GetWindowThreadProcessId(hwnd, c.byref(owner))
        ui.GetClassNameW(hwnd,name,len(name))
    match = pid == owner.value and name.value.startswith("GLFW")
    visible = match and bool(ui.IsWindowVisible(hwnd))
    iconic = match and bool(ui.IsIconic(hwnd))
    return dict(matched=match, visible=visible, minimized=iconic,cursorScope=cursor_scope(hwnd) if match else "unavailable",
                foreground=bool(visible and not iconic and ui.GetForegroundWindow()==hwnd))


def existing(game, pid=None, activate=False):
    """Find ordinary visible clients by explicit gameDir without printing their launch arguments."""
    try:
        import psutil
    except ImportError:
        raise ValueError("识别普通客户端需要 psutil，协作端无需此依赖") from None
    game = Path(game).resolve(strict=True)
    if any((game/name).exists() for name in (MARKER, LEGACY_MARKER, ".aero-test-only", ".cotick-plain")):
        raise ValueError("此目录是专用调试实例，请使用对应的交接流程")
    matches = []
    for proc in psutil.process_iter(["pid","name"]):
        if pid and proc.pid != pid:
            continue
        if (proc.info["name"] or "").lower() not in {"java.exe","javaw.exe"}:
            continue
        try:
            stamp = process_stamp(proc.pid)
            args = proc.cmdline()
            if "--gameDir" not in args or not stamp:
                continue
            folder = Path(args[args.index("--gameDir")+1])
            if not folder.is_absolute() or folder.resolve()!=game:
                continue
            @c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            def collect(hwnd, _):
                if window(proc.pid, hwnd)["visible"]:
                    matches.append({"pid":proc.pid,"created":stamp,"hwnd":hwnd})
                return True
            ui.EnumWindows(collect,0)
        except (psutil.Error, OSError, IndexError, ValueError):
            continue
    if len(matches)!=1:
        raise ValueError(f"与指定 gameDir 匹配的可见 GLFW 窗口有 {len(matches)} 个，请核对实例与 PID")
    item = matches[0]
    hwnd = item["hwnd"]
    def state():
        view = window(item["pid"],hwnd)
        if not live(item) or not view["visible"]:
            raise ValueError("目标窗口或进程已变化")
        return view
    view = state()
    if activate and not view["foreground"]:
        if view["minimized"]:
            ui.ShowWindowAsync(hwnd,9)
            time.sleep(.15)
        state()
        ui.SetForegroundWindow(hwnd)
        time.sleep(.2)
        view = state()
    return {**item, **view, "gameDir":str(game), "control":"log-only"}
