"""Minimal local probes. Choose the missing signal before creating any code."""
from __future__ import annotations
import argparse
from pathlib import Path
import re
import subprocess
import zipfile
import observe
import plain
import preference
import probe_build
import probe_source
import probe_target
from plain_session import put
from samples import read, summarize
from runtime import ROOT, check, clean, jsonfile


def outside(project, instance):
    root = clean(project)
    install = Path(instance).resolve().parent.parent
    check(all(p!=root and p not in root.parents for p in (ROOT,install)),
          "工程应建在工具和 MC 安装目录之外")
    return root


def init(a):
    signals = [s.strip() for s in a.signals.split(",") if s.strip()]
    plan,_ = probe_target.environment(a.instance,a.jdk,signals,a.hook,a.target)
    plan["values"] = sorted(set(a.value))
    files = probe_source.files(plan)
    result = {k:plan[k] for k in ("minecraft","fabric","java","namespace","points","values")}
    result["compiled"] = False
    if a.action=="init":
        root = outside(a.project,plan["instance"])
        check(not root.exists(),"请用新的本地目录，保留原工程和手写代码")
        root.mkdir(parents=True)
        for n,source in files.items():
            path = root/n
            path.parent.mkdir(exist_ok=True,parents=True)
            with path.open("x",encoding="utf8",newline="\n") as out:
                out.write(source)
        put(root/"probe.json",plan)
        result["project"] = str(root)
    return result


def build(project,retry=False):
    preference.require_full()
    root = clean(project)
    plan = jsonfile(clean(root/"probe.json"))
    outside(root,plan["instance"])
    check(plan.get("schema")==1,"不支持的本地工程版本")
    now,cp = probe_target.environment(plan["instance"],plan["jdk"],plan["signals"],plan["hooks"],plan["target"])
    check({k:v for k,v in plan.items() if k!="values"}==now,
          "实例、目标 Mod、依赖或探针位置已变更。新建工程后只迁移需要的自定义逻辑")
    output = probe_build.compile_local(root,plan["jdk"],plan["java"],cp,plan,retry=retry)
    return plan,{**output,"signals":[p["label"] for p in plan["points"]],"minecraft":plan["minecraft"]}


def experiment(a):
    if a.op=="smoke":
        check(a.isolated_guest,"已阻止后台开游戏。请用 probe prepare 准备，等用户明确接手后再 plain take")
    plan,out = build(a.project)
    check(not (a.instance or a.jdk),"环境已由 probe init 固定，不要重复指定 --instance 或 --jdk")
    a.instance,a.jdk = Path(plan["instance"]),Path(plan["jdk"])
    if plan["target"]:
        a.mod = [Path(plan["target"]),*a.mod]
    a.local_probe = {**out,"client_sha256":plan["client_sha256"],"mod":plan["mod"]}
    result = plain.run(a)
    if a.op=="smoke":
        result["samples"] = read(a.run)
        result["verified"] = bool(result["verified"] and result["samples"]["verified"])
        result.pop("report",None)
        put(clean(a.run)/"probe-result.json",result)
    return result


def cli():
    p = argparse.ArgumentParser(prog="cotick.py probe",description=__doc__)
    choices = p.add_subparsers(dest="action",required=True)
    i = choices.add_parser("inspect",help="只读列举本地待测 JAR 的类或可执行方法")
    i.add_argument("--target",type=Path,required=True)
    i.add_argument("--class",dest="owner")
    i.add_argument("--find",default="")
    i.add_argument("--limit",type=int,default=12)
    for action in ("plan","init"):
        i = choices.add_parser(action,help="检查本机映射与方法"+("，写入新的工程" if action=="init" else "，不写文件"))
        if action=="init":
            i.add_argument("project",type=Path)
        i.add_argument("--instance",type=Path)
        i.add_argument("--jdk",type=Path)
        i.add_argument("--signals",default="",help="按需选择 client,server,frame 的子集")
        i.add_argument("--target",type=Path,help="单个本地待测 Fabric Mod")
        i.add_argument("--hook",action="append",default=[],help="例如 roll=demo.Flight#tick()V，可重复")
        i.add_argument("--value",action="append",default=[],help="明确记录指定标签的数值或布尔返回值")
    i = choices.add_parser("build",help="复核目标，在本地编译或复用缓存")
    i.add_argument("project",type=Path)
    i.add_argument("--retry",action="store_true",help="显式重试相同的失败输入")
    i = choices.add_parser("read",help="只读人机协作局或封存局的样本摘要")
    i.add_argument("run",type=Path)
    i.add_argument("--seconds",type=float,help="只看最近 N 秒")
    i = choices.add_parser("legacy",help="可选，仅为 26.2 同进程交接准备旧版兼容源码")
    group = i.add_mutually_exclusive_group(required=True)
    group.add_argument("--source",type=Path,help="已保存的 3.1.1 的 bridge 目录")
    group.add_argument("--fetch",action="store_true",help="按固定提交按需获取经校验的兼容源码")
    for action in ("prepare","smoke"):
        choices.add_parser(action,help="项目路径 + 记录目录，另支持 plain "+action+" 的实验选项")
    return p


def run(argv):
    if argv[:1] in (["prepare"],["smoke"]) and len(argv)>1 and argv[1] not in ("-h","--help"):
        preference.require_full()
        a = plain.cli().parse_args([argv[0],*argv[2:]])
        a.project = Path(argv[1])
        return experiment(a)
    a = cli().parse_args(argv)
    if a.action=="read":
        return read(a.run,a.seconds)
    preference.require_full()
    if a.action=="inspect":
        return probe_target.inspect(a.target,a.owner,a.find,a.limit)
    if a.action in ("plan","init"):
        return init(a)
    if a.action=="build":
        return build(a.project,a.retry)[1]
    if a.action=="legacy":
        import probe_compat
        return probe_compat.obtain(a.source)
    raise ValueError(f"用法 probe {a.action} <工程目录> <记录目录> [实验选项]")


def main(argv):
    try:
        result = run(argv)
        observe.emit(result)
        return 3 if result.get("verified") is False else 0
    except (ValueError,OSError,KeyError,TypeError,IndexError,zipfile.BadZipFile,subprocess.SubprocessError,
            RuntimeError,EOFError,OverflowError,re.error) as error:
        observe.emit({"error":str(error),"op":"probe"})
        return 2
    except KeyboardInterrupt:
        return 130
