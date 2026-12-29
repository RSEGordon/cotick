"""同刻 CoTick · 脚本优先，无需安装 CoTick Mod。"""
from __future__ import annotations
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import time
import zipfile

from control import now_ms,tail,complete_lines
import observe
import plain_launch as launch
import plain_trace
import plain_profile as profile
from plain_session import Plain,init,records
from runtime import check,clean,jsonfile,ROOT
import winlocal


def cli():
    root=argparse.ArgumentParser(prog="cotick.py plain",description=__doc__)
    items=root.add_subparsers(required=True,dest="op")
    def add(op,help,session=True):
        p=items.add_parser(op,help=help,description=help)
        if session:p.add_argument("run",type=Path,help="独立记录目录，首次须不存在")
        return p
    def output(p):
        p.add_argument("--html",type=Path,help="新建本地交互报告")
        p.add_argument("--csv",type=Path,help="新建数值表")
    add("list","列出本机完整的候选原版资源",False)
    add("cursor","只读检查当前桌面光标活动范围。不打开 MC，不改变系统状态",False)
    for op,help in (("doctor","离线核验 Java 和原版文件"),("prepare","仅准备独立实例，等用户明确接手后才开窗口"),
                    ("background","隐藏启动，后台持续观察。可用 take 接手原进程，back 交还后重新隐藏"),
                    ("smoke","后台独立测试，隔离鼠标、截图、录制性能并保存退出")):
        p=add(op,help,op!="doctor")
        p.add_argument("--instance",type=Path,help="已安装的本机版本目录")
        p.add_argument("--jdk",type=Path,help="Java 根目录")
        if op=="doctor":continue
        scene=p.add_mutually_exclusive_group()
        scene.add_argument("--world",type=Path,help="只复制已关闭且同 DataVersion 的原版世界")
        if op in ("prepare","background"):
            scene.add_argument("--menu",action="store_true")
        if op=="background":
            p.add_argument("--idle",type=int,default=900,help="后台最长运行秒数，接手后停止计时，交还后重新计时")
        if op=="prepare":
            p.add_argument("--no-cursor-guard",action="store_true",help="失焦后即使检测到持续鼠标限制，也只警告，不自动最小化独立测试端")
        p.add_argument("--size",type=int,nargs=2,default=(1280,720))
        p.add_argument("--fps",type=int,default=60)
        p.add_argument("--trace",action="store_true",help="仅新建超平坦世界，生成原版数据包，记录集成服位置、运动和朝向")
        p.add_argument("--seat",help="配合 --trace 使用，自动乘坐 minecraft:minecart 或 FlyMe 开发载具")
        p.add_argument("--mod",type=Path,action="append",default=[],help="可选，只加载明确指定的待测 Fabric Mod 及依赖，禁止 CoTick 探针")
        p.add_argument("--pack",type=Path,action="append",default=[],help="可选，指定本地 FlyMe 载具包")
        p.add_argument("--flyme-dev",action="store_true",help="仅在有 FlyMe 的实验端开启开发载具指令")
        if op=="smoke":
            p.add_argument("--isolated-guest",action="store_true",help=argparse.SUPPRESS)
            action=p.add_mutually_exclusive_group()
            action.add_argument("--walk",type=float,default=0,help="只在隔离测试桌面内按 W 约定秒数（0–8），默认静止")
            action.add_argument("--replay",type=Path,help="只在新建隔离桌面内近似重放一段已记录的移动意图，需 --trace")
            p.add_argument("--from-tick",type=int,help="轨迹中的起始游戏刻，默认从首次移动意图开始")
            p.add_argument("--ticks",type=int,default=160,help="重演长度上限，默认 160 刻")
            output(p)
    p=add("attach","只读接入当前桌面的普通客户端，不改实例或抢焦点")
    p.add_argument("--game",type=Path,required=True,help="进程使用的 gameDir")
    p.add_argument("--pid",type=int)
    add("status","查看游戏、窗口焦点、光标范围及采样器状态")
    add("take","用户明确要求后启动或恢复当前窗口，只请求一次焦点")
    p=add("back","明确交还后回到只读观察。常驻局重新隐藏，普通客户端原样保留")
    p.add_argument("--released",action="store_true",required=True)
    add("monitor","重连已离线的后台监测器")
    p=add("mark","在当前时刻打标，不给游戏发送输入")
    p.add_argument("note",nargs="?",default="",help="可选简短说明，仅本地保存")
    p=add("watch","持续读取近期采样与事件，不索取控制权")
    p.add_argument("--seconds",type=float,default=12)
    p.add_argument("--until-back",action="store_true")
    p=add("report","查看标记前后窗口，汇总进程、异常和原版记录")
    output(p)
    p.add_argument("--last",type=int,default=1,help="从最近标记算起，1 为最新。F2 生成文件也算标记")
    p.add_argument("--before",type=float,default=10)
    p.add_argument("--after",type=float,default=5)
    p.add_argument("--profile",type=int,help="指定已采集的性能记录编号，默认最新两份")
    p=add("profile","离线解析原版 F3+L 性能 ZIP。可比较两份记录",False)
    p.add_argument("zip",type=Path)
    p.add_argument("--compare",type=Path)
    output(p)
    add("stop","停止观察。只对已交回的独立测试端请求正常保存退出")
    return root


def prepare(a,private=False):
    root=clean(a.run)
    check(not root.exists() and ROOT not in root.parents,"请在工具目录外指定一个全新路径")
    background=getattr(a,"op",None)=="background"
    if background:
        check(not private and 60<=a.idle<=86400,"后台运行时间限 60–86400 秒")
    meta=launch.prepare(root/"game",a.instance,a.jdk,a.world,getattr(a,"menu",False),a.size,a.fps,
                        a.trace,a.seat,a.mod,a.pack,a.flyme_dev,getattr(a,"local_probe",None),background,
                        defer=not private and not background and not getattr(a,"no_cursor_guard",False))
    meta["cursor_guard"]=not getattr(a,"no_cursor_guard",False)
    if background:
        meta.update(background=True,idle=a.idle)
    return init(root,meta,private=private)


def report(s,html=None,table=None,last=1,before=10,after=5,number=None):
    check(0<=before<=300 and 0<=after<=300 and 1<=last<=100000,"时间窗口限 0–300 秒，标记序号从 1 开始")
    for path in (html,table):
        if path:check(s.game not in clean(path).parents,"报告请保存在游戏目录外")
    samples=list(records(s.root/"samples.jsonl"))
    trace=list(records(s.root/"motion.jsonl"))
    events=sorted(records(s.root/"events.jsonl"),key=lambda e:e["ms"])
    counts=Counter()
    for e in events:counts[e["kind"]]+=e.get("count",1)
    marks=[e for e in events if e["kind"] in ("mark","screenshot")]
    profiles=[e["number"] for e in events if e["kind"]=="profile"]
    if number is not None:
        check(number in profiles,"未找到指定性能记录")
        profiles=[number]
    selected=profiles[-2:]
    data=[jsonfile(clean(s.root/f"profile-{n:03d}.json")) for n in selected]
    summary={"mode":s.meta["mode"],"coTickProbe":None if s.attached else bool(s.meta.get("probe")),
             "minecraft":s.meta.get("minecraft"),"samples":len(samples),"totals":dict(counts),
             "profileNumbers":selected,"profiles":[p["summary"] for p in data]}
    if len(data)==2:summary["delta_B_minus_A"]=profile.compare(*summary["profiles"])
    if s.meta.get("trace"):summary["trace"]=plain_trace.summary(trace)
    if s.meta.get("replay"):
        import plain_replay
        summary["replay"]=plain_replay.comparison(s.meta["replay"],trace)
    if samples:
        for key in ("cpu_pct","rss_mib"):
            values=[r[key] for r in samples if r.get(key) is not None]
            if values:summary["peak_"+key]=max(values)
    check(last==1 or last<=len(marks),"标记序号不存在")
    if marks:
        mark=marks[-last]
        a,b=mark["ms"]-round(before*1000),mark["ms"]+round(after*1000)
        segment=[r for r in samples if a<=r["ms"]<=b]
        window=[e for e in events if a<=e["ms"]<=b]
        gaps=[y["ms"]-x["ms"] for x,y in zip(segment,segment[1:])]
        summary["focus"]={"mark":mark,"before_s":before,"after_s":after,"samples":len(segment),
             "complete":bool(segment and segment[0]["ms"]<=a+750 and segment[-1]["ms"]>=b-750 and
                              samples[0]["ms"]<=a and samples[-1]["ms"]>=b and max(gaps or [0])<1500),
             "counts":dict(sum_counts(window)),
             "peak_rss_mib":max((r["rss_mib"] for r in segment if r.get("rss_mib") is not None),default=None),
             "peak_cpu_pct":max((r["cpu_pct"] for r in segment if r.get("cpu_pct") is not None),default=None)}
        if trace:summary["focus"]["trace"]=plain_trace.summary([r for r in trace if a<=r["ms"]<=b])
    doc={"samples":samples,"events":events,"profiles":data,"trace":trace,"metadata":{k:v for k,v in summary.items() if k!="profiles"}}
    summary.update(profile.export(doc,html,table))
    return summary


def sum_counts(events):
    result=Counter()
    for row in events:result[row["kind"]]+=row.get("count",1)
    return result


def watch(s,seconds,until):
    check(.25<=seconds<=3600,"观察时长限 0.25–3600 秒")
    end=time.monotonic()+seconds
    since=now_ms()-1000
    count=0
    while True:
        current=s.refresh().status()
        obs=current["observer"]
        events=[e for e in complete_lines(tail(s.root/"events.jsonl")) if e["ms"]>since]
        since=max([e["ms"] for e in events]+[since])
        observe.emit({"phase":current["phase"],"online":obs["online"],"sample":obs.get("sample"),"motion":obs.get("motion"),"events":events})
        count+=1
        if (until and current["phase"]!="USER") or not current["alive"] or not obs["online"] or time.monotonic()>=end:break
        time.sleep(min(1,max(.01,end-time.monotonic())))
    return {"readings":count,"phase":current["phase"],"alive":current["alive"],"online":obs["online"]}


def run(a):
    if a.op=="profile":return profile.analyze(a.zip,a.compare,a.html,a.csv)
    check(os.name=="nt" or a.op=="report","当前版本的客户端协作仅支持 Windows")
    if a.op=="list":return {"instances":launch.discover()}
    if a.op=="cursor":return winlocal.cursor_info()
    if a.op=="doctor":return launch.layout(a.instance,a.jdk,True)[0]
    if a.op=="smoke":
        import plain_smoke
        return plain_smoke.smoke(a)
    if a.op=="prepare":return prepare(a).status()
    if a.op=="background":
        s=prepare(a)
        s.launch()
        s.refresh()
        result=s.status()
        import window_guard
        result["mouse"]=window_guard.evidence(s.game,"live")
        result["verified"]=bool(result["mouse"]["loaded"] and result["alive"] and result["observer"]["online"]
                                and result["quiet"]["options"] and result["quiet"]["openal"]!="other"
                                and not result["os"]["visible"] and result["os"]["matched"] and not result["cursorWarning"])
        if not result["verified"] and s.live() and s.refresh().meta["phase"]=="OBSERVE":
            result["cleanup"]=s.stop()
        return result
    if a.op=="attach":
        game=clean(a.game)
        check(a.pid is None or a.pid>0,"PID 无效")
        meta=winlocal.existing(game,a.pid)
        s=init(a.run,dict(game=str(game),**{k:meta[k] for k in ("pid","created","hwnd")}),attached=True)
        s.monitor()
        return s.status()
    s=Plain(a.run)
    if a.op=="status":return s.status()
    if a.op=="take":return s.take()
    if a.op=="back":return s.back(a.released)
    if a.op=="monitor":return {"observer":s.monitor()}
    if a.op=="mark":
        check(s.live() and s.meta["phase"]!="CLOSED" and s.observer()["online"],"没有在线监测器")
        check(len(a.note)<=120 and not re.search(r"[\x00-\x1f]",a.note) and not observe.SENSITIVE.search(a.note),
              "请用不含凭据的简短标注")
        s.event("mark",note=a.note)
        return {"marked":True,"phase":s.meta["phase"]}
    if a.op=="watch":return watch(s,a.seconds,a.until_back)
    if a.op=="report":return report(s,a.html,a.csv,a.last,a.before,a.after,a.profile)
    if a.op=="stop":return s.stop()
    raise ValueError("未知操作")


def main(argv):
    a=cli().parse_args(argv)
    try:
        result=run(a)
        observe.emit(result)
        return 3 if result.get("verified") is False else 0
    except (ValueError,OSError,KeyError,TypeError,zipfile.BadZipFile,subprocess.SubprocessError,RuntimeError,
            EOFError,csv.Error,OverflowError,IndexError) as e:
        observe.emit({"error":str(e),"op":"plain "+a.op})
        return 2
    except KeyboardInterrupt:return 130
