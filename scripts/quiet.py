"""Silent disposable Minecraft clients. No mixer, registry or installed profile changes."""
from __future__ import annotations
import os
import re

from runtime import check,clean

# The first-run voice uses a separate speech engine and can play even at master volume zero.
OPTIONS = {"onboardAccessibility":"false","narrator":"0","narratorHotkey":"false",
           "tutorialStep":"none","soundCategory_master":"0.0"}
DEVICE = re.compile(rb"^(?:\[\d\d:\d\d:\d\d\] )?\[Render thread/INFO\](?: \([^)]{1,64}\))?:? OpenAL initialized on device (.+?)\s*$")


def write(game,lines):
    """Called only by the two new-game launchers. Refuse to replace existing options."""
    path=clean(game/"options.txt")
    names=[line.partition(":")[0] for line in lines]
    check(len(names)==len(set(names)) and not set(names)&OPTIONS.keys(),"重复的测试端设置")
    with path.open("x",encoding="utf-8",newline="\n") as out:
        out.write("\n".join([*lines,*(f"{k}:{v}" for k,v in OPTIONS.items())])+"\n")


def configured(game):
    try:
        path=clean(game/"options.txt")
        if path.stat().st_size>1024*1024:return False
        data={}
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key,_,v=line.partition(":")
            if key in OPTIONS:
                if key in data:return False
                data[key]=v
        return data==OPTIONS
    except (OSError,UnicodeError,ValueError):
        return False


def environment(game):
    check(configured(game),"测试端缺少静音或跳过朗读引导的设置，未启动。请用当前版本新建测试局")
    # No user-wide OpenAL overrides. Supply both the per-child driver and a local config.
    cfg=clean(game/"temp"/"cotick-alsoft.ini")
    with cfg.open("x",encoding="ascii",newline="\n") as f:
        f.write("[general]\ndrivers=null\n")
    env={k:v for k,v in os.environ.items() if k.upper() in {
        "WINDIR","SYSTEMROOT","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS"}}
    env.update(ALSOFT_DRIVERS="null",ALSOFT_CONF=str(cfg),TEMP=str(game/"temp"),TMP=str(game/"temp"),
               APPDATA=str(game/"home"),LOCALAPPDATA=str(game/"home"),USERPROFILE=str(game/"home"))
    return env


def mute_process(pid):
    """Mute a test process's Windows audio sessions without touching other apps."""
    try:
        from audio_guard import mute_process as mute
        return mute(pid)
    except (ImportError,OSError,TypeError,ValueError):
        return 0


def device(line):
    if b"OpenAL initialized on device" not in line:return None
    m=DEVICE.search(line)
    if not m:return None
    return "null" if m[1] in (b"No Output",b"OpenAL Soft on No Output") else "other"


def status(game,totals=None):
    """Never report a device name. An unconfirmed driver is distinct from a silent one."""
    result={"options":configured(game),"openal":"unconfirmed","audioSessionMuted":False}
    try:
        with clean(game/"logs/latest.log").open("rb") as f:
            data=f.read(1024*1024)
            if len(data)==1024*1024:
                f.seek(0,2)
                f.seek(max(len(data),f.tell()-262144))
                data+=b"\n"+f.read(262144)
            for line in data.splitlines():
                state=device(line)
                if state:
                    result["openal"]=state
                    if state=="other":break
    except (OSError,ValueError):
        pass
    if totals and totals.get("audio-other"):
        result["openal"]="other"
    elif totals and totals.get("audio-null") and result["openal"]=="unconfirmed":
        result["openal"]="null"
    result["audioSessionMuted"]=bool(totals and totals.get("audio-muted"))
    result["verified"]=result["options"] and result["openal"]=="null"
    return result
