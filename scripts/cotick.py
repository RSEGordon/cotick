"""同刻 CoTick · 两种模式都先用 plain。完整版按需使用 probe，旧版 start 为 26.2 兼容入口。"""
import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode=True
import observe
import runtime
import winlocal
import preference
from control import Session

KEYS = "forward back left right jump sneak sprint use attack".split()


def parser():
    root=argparse.ArgumentParser(description=__doc__)
    subs=root.add_subparsers(dest="op", required=True)
    def add(name,help,run=False):
        item=subs.add_parser(name,help=help,description=help)
        if run:
            item.add_argument("run",type=Path,help="本次隔离 gameDir")
        return item
    add("plain","默认路径，无需 CoTick Mod。用 plain -h 查看交接、后台测试与性能分析")
    add("probe","按对话中的问题选择信号，在本机生成并编译最小探针。用 probe -h 查看")
    for action,help in [("doctor","只读核实本机环境、游戏版本和模组"),("build","从源码离线构建新的探针 JAR"),
                        ("start","26.2 兼容入口。需要明确接手或独立测试机")]:
        p=add(action,help,action=="start")
        source=p.add_mutually_exclusive_group()
        source.add_argument("--sandbox",type=Path,help="含 lib/minecraft-26.2.jar 和 assets 的实验环境")
        source.add_argument("--instance",type=Path,help="含完整 Fabric 版本 JSON 与同名 JAR 的版本目录")
        p.add_argument("--jdk",type=Path,help="JDK 25 根目录")
        if action=="build":
            p.add_argument("--out",type=Path,required=True)
            continue
        scene=p.add_mutually_exclusive_group()
        scene.add_argument("--world",type=Path,help="复制已关闭的 26.2 世界，仅对副本操作")
        scene.add_argument("--menu",action="store_true",help="停在主菜单")
        p.add_argument("--mod",action="append",type=Path,default=[],help="明确加入的本地 Fabric JAR，可多次指定")
        p.add_argument("--pack",action="append",type=Path,default=[],help="复制本地 FlyMe 载具包 ZIP，可多次指定")
        p.add_argument("--flyme-dev",action="store_true",help="在隔离测试端启用 FlyMe 开发指令")
        p.add_argument("--no-hotkeys",action="store_true",help="有按键冲突时仅通过对话交接和打标")
        p.add_argument("--no-hud",action="store_true",help="隐藏协作状态栏，游戏内 F7 可切换")
        p.add_argument("--no-captures",action="store_true",help="禁用 F8 的游戏画面留存")
        p.add_argument("--gamepad",type=int,help="仅在主动选择后采集本窗口游戏操作中的 GLFW 手柄槽位 0–15")
        p.add_argument("--gap-ms",type=int,default=200,help="后台检测长刻及长帧的阈值")
        p.add_argument("--on-return",choices=["hold","continue"],default="hold",help="交还后暂停世界或继续运行")
        p.add_argument("--config",type=Path,action="append",default=[],help="复制一份明确指定的顶层配置文件")
        p.add_argument("--replay-bind",action="append",default=[],help="额外允许重演的模组游戏按键注册名")
        p.add_argument("--idle",type=int,default=900,help="仅 AGENT 模式空闲退出秒数，默认 900")
        p.add_argument("--size",nargs=2,type=int,metavar=("WIDTH","HEIGHT"),default=[1280,720])
        p.add_argument("--fps",type=int,default=60)
        if action=="start":
            p.add_argument("--seat",help="就绪后先核实乘坐指定 FlyMe 载具，配合 --flyme-dev")
            controls=p.add_mutually_exclusive_group()
            controls.add_argument("--no-wait",action="store_true",help="登记进程后返回，另用 ready 核实")
            controls.add_argument("--take",action="store_true",help="目标就绪后直接交给用户")
            p.add_argument("--isolated-guest",action="store_true",help="仅在单独虚拟机或专用测试机进行本次后台实验")
            p.add_argument("--timeout",type=float,default=120)
    add("ready","限时等到世界或指定主菜单就绪",True).add_argument("--timeout",type=float,default=15)
    add("status","读取心跳、控制权、Windows 前台和本刻遥测",True)
    add("monitor","检查本局监测器，在中断时重连",True)
    p=add("incidents","最近的告警和已经归档的现场",True)
    p.add_argument("--last",type=int,default=12)
    p=add("incident","按 F8、命名标记或自动告警导出前 10 秒及后 5 秒",True)
    p.add_argument("--mark",default="last")
    p.add_argument("--out",type=Path,required=True)
    for cmd,help in (("tape","检查接手片段和重演前提"),("replay","对已就位的目标局施加源片段的输入"),
                     ("retest","从源局重建隔离测试端，重演并比较，可替换同 ID 构建"),("compare","对已完成的重演重新生成对照")):
        p=add(cmd,help,True)
        if cmd!="tape": p.add_argument("target",type=Path,help="目标局 gameDir，retest 必须指定新目录")
        if cmd!="tape": p.add_argument("--html",type=Path,help="另存可拖动的逐刻对照报告")
        p.add_argument("--handoff-index",type=int,default=0,help="从 1 开始的接手段序号，默认最近一次")
        p.add_argument("--keys-only",action="store_true",help="仅用观察到的按键做近似对照，忽略鼠标、手柄等缺项")
        p.add_argument("--replay-bind",action="append",default=[],help="附加放行的模组玩法键，须在目标启动时一并放行")
        if cmd in ("replay","retest"):
            p.add_argument("--allow-offset",action="store_true",help="明确允许不同起点，仅作相对对照")
        if cmd=="retest":
            p.add_argument("--isolated-guest",action="store_true",help="仅在单独虚拟机或专用测试机进行本次重演")
            p.add_argument("--world",type=Path,help="源局起始世界，需关闭且指纹一致")
            p.add_argument("--replace",type=Path,action="append",default=[],help="同 ID 的新目标模组 JAR，可指定多次")
            p.add_argument("--keep",action="store_true",help="重演结束后保留目标局并暂停")
            p.add_argument("--timeout",type=float,default=165)
    for name,desc in [("view","仅展示，冻结模拟输入，F10 可接手"),("take","立即停止自动操作并交给用户"),
                      ("back","用户明确归还后自动隐藏"),("move","在后台按游戏刻执行限时输入"),
                      ("halt","中断本局的模拟输入"),("vehicle","在开发模式请求 FlyMe 载具并核实乘坐状态"),
                      ("mark","写入本次复现的时间标记"),("shot","在后台保存游戏内 PNG"),
                      ("hold","后台保留当前单人世界现场"),("resume","在后台解除探针暂停"),
                      ("ping","延长后台试验空闲期"),("stop","仅后台模式，正常保存退出并核查退出码")]:
        p=add(name,desc,True)
        p.add_argument("--timeout",type=float,default=25 if name=="take" else 6,help="等待回执秒数")
        if name=="back":
            p.add_argument("--released",action="store_true",required=True,help="用户已明确交还控制权")
        if name=="move":
            p.add_argument("--keys",nargs="+",choices=KEYS,default=[])
            p.add_argument("--bind",action="append",default=[],help="按模组注册的单一 KeyMapping 名模拟，可重复")
            p.add_argument("--ticks",type=int,default=1)
            p.add_argument("--dx",type=float,default=0,help="每刻游戏内相对鼠标 X")
            p.add_argument("--dy",type=float,default=0,help="每刻游戏内相对鼠标 Y")
        if name=="vehicle":
            p.add_argument("vehicle",help="包内载具定义 ID")
        if name=="mark":
            p.add_argument("note",help="标记名，最长 120 字符")
    p=add("events","列出最近的操作、控制权变化与标记",True)
    p.add_argument("--last",type=int,default=15)
    p=add("holds","列出暂停及归还后各自的双端位移和时长",True)
    p.add_argument("--last",type=int,default=8)
    p=add("report","分析最近几秒或指定标记前后的遥测",True)
    select=p.add_mutually_exclusive_group()
    select.add_argument("--mark",help="last、标记名或标记所在的客户端 tick")
    select.add_argument("--handoff",action="store_true",help="回看最近完整或正在进行的用户接手时段")
    p.add_argument("--handoff-index",type=int,default=0,help="指定接手段，1 为最早一段，单独使用即可")
    p.add_argument("--before",type=float,default=5)
    p.add_argument("--after",type=float,default=3)
    p.add_argument("--csv",type=Path,help="另存到未使用的 CSV 路径")
    p.add_argument("--server-csv",type=Path,help="导出独立服务端流，不使用客户端抽样补齐")
    p.add_argument("--html",type=Path,help="生成可拖动的本地 HTML 时间线")
    for action,help in [("watch","只读跟踪本局遥测、异常和标记"),("follow","从当前末尾只读跟踪已有客户端的日志")]:
        p=add(action,help,action=="watch")
        if action=="watch":
            p.add_argument("--interval",type=float,default=2)
            p.add_argument("--recent",type=float,help="默认回读最近一次接手以来的记录，连续观察可设为 0")
            p.add_argument("--gap-ms",type=float,default=200,help="长刻或长帧提示阈值，毫秒")
            p.add_argument("--until-back",action="store_true",help="交还时可提前结束观察")
        else:
            p.add_argument("log",type=Path)
        p.add_argument("--seconds",type=float,default=10)
        p.add_argument("--pattern",default=observe.DIAGNOSTIC,help="日志筛选正则")
    p=add("window","只按 gameDir 和进程身份定位常规客户端。显式指定 --raise 才激活窗口")
    p.add_argument("game",type=Path)
    p.add_argument("--pid",type=int)
    p.add_argument("--raise",action="store_true",dest="activate")
    return root


def run(a):
    if a.op in ("start","retest"):
        runtime.check_launch(a)
    if a.op in ("build","start","retest"):
        preference.require_full()
    if a.op=="build":
        return runtime.build(a)
    if a.op=="doctor":
        return runtime.prepare(a,dry=True)
    if a.op=="follow":
        return observe.follow(a.log,a.seconds,a.pattern)
    if a.op=="window":
        result=winlocal.existing(a.game,a.pid,a.activate)
        if a.activate:
            result["verified"]=result["foreground"]
        return result
    if a.op=="start":
        runtime.check(not a.seat or (a.flyme_dev and not a.no_wait and not a.menu), "--seat 需要 --flyme-dev 并等待世界就绪")
        info=runtime.prepare(a)
        result={k:info[k] for k in ("run","pid","scene","idle","minecraft","loader","monitor_ready")}
        observe.emit({"started":result})
        if a.no_wait:
            return {"ready":"pending"}
        s=Session(a.run)
        state=s.wait_ready(a.timeout)
        if a.seat and state.get("mode")=="AGENT":
            seat=s.send("vehicle",vehicle=a.seat)
            if not seat["verified"]:
                return seat
            state=seat["state"]
        if a.take and state.get("mode")=="AGENT":
            return s.send("take",timeout=25)
        return state
    s=Session(a.run)
    if a.op in ("tape","replay","retest","compare"):
        import playback
        tape=playback.extract(s,a.handoff_index,a.keys_only,a.replay_bind)
        if a.op=="tape": return tape.summary
        if a.html:
            runtime.check(a.html.suffix.lower()==".html" and not a.html.exists() and a.html.parent.is_dir(),"需要未占用的 .html 路径")
        if a.op=="retest": return playback.retest(s,tape,a)
        target=Session(a.target)
        if a.op=="compare":
            summary,delta=playback.compare(s,target,tape)
            if a.html: summary["html"]=playback.render(s,target,summary,delta,a.html)
            return summary
        return playback.replay(target,s,tape,a.allow_offset,a.html)
    if a.op=="ready":
        return s.wait_ready(a.timeout)
    if a.op=="status":
        return s.status()
    if a.op=="monitor":
        from observer import launch
        runtime.check(s.live() and s.meta.get("monitor"),"仅能重连运行中的 3.0 协作端")
        state=launch(s)
        return {"monitor":state,"verified":state.get("online",False)}
    if a.op=="incidents":
        from incidents import records
        runtime.check(1<=a.last<=1000,"记录数限 1–1000")
        return {"observer":s.observer(),"alerts":list(records(s,"alerts"))[-a.last:],
                "archives":list(records(s,"incidents"))[-a.last:]}
    if a.op=="incident":
        from incidents import export
        return export(s,a.mark,a.out)
    if a.op=="events":
        runtime.check(1<=a.last<=1000, "事件数限 1–1000")
        return {"events":list(observe.events_for(s))[-a.last:]}
    if a.op=="holds":
        runtime.check(1<=a.last<=100,"暂停段数限 1–100")
        events=list(observe.events_for(s))
        newest=s.latest()
        runtime.check(newest,"本局尚无样本")
        return {"holds":[observe.hold_summary(s,events,e,newest["ms"]) for e in
                         [h for h in events if h["kind"]=="hold"][-a.last:]]}
    if a.op=="watch":
        return {"watch":observe.watch(s,a.seconds,a.interval,a.pattern,a.until_back,a.recent,a.gap_ms)}
    if a.op=="report":
        return observe.report(s,a.before,a.after,a.mark,a.csv,a.handoff,a.html,a.server_csv,a.handoff_index)
    params={k:v for k,v in vars(a).items() if k not in ("op","run","timeout")}
    if a.op=="move":
        params["keys"] = params["keys"] + params.pop("bind")
    return s.send(a.op,timeout=a.timeout,**params)


def main():
    if sys.argv[1:2]==["probe"]:
        if not Path(__file__).with_name("probe.py").is_file():
            observe.emit({"error":"本地没有构建脚本。用户选择完整版后运行 update.py --choose full"})
            return 2
        import probe
        return probe.main(sys.argv[2:])
    if sys.argv[1:2]==["plain"]:
        import plain
        return plain.main(sys.argv[2:])
    args=parser().parse_args()
    try:
        result=run(args)
        observe.emit(result)
        if result.get("verified") is False:
            return 3
        return 0
    except (ValueError,OSError,KeyError,TypeError,zipfile.BadZipFile,subprocess.CalledProcessError,re.error) as error:
        observe.emit({"error":str(error),"op":args.op})
        return 2
    except KeyboardInterrupt:
        return 130


if __name__=="__main__":
    sys.exit(main())
