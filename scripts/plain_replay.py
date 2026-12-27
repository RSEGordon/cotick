"""Short movement approximation on the private test desktop. Never executes code from recorded data."""
from __future__ import annotations
import time
from plain_trace import INPUTS
from plain_session import Plain,records
from runtime import check

# A posted Shift can be released by native modifier checks on a non-input desktop.
# Use a non-modifier only in the new, unlaunched private replay instance.
VKEYS=dict(zip(INPUTS,(ord("W"),ord("S"),ord("A"),ord("D"),0x20,ord("Y"),0xA2)))


def prepare_bindings(session,plan):
    from runtime import clean,sha
    if not plan or not any("sneak" in keys for keys in plan["frames"]):return {}
    check(session.private and not session.attached and session.meta["phase"]=="READY" and
          session.meta["scene"]=="flat" and not session.meta.get("pid"),"只允许在未启动的独立重演实例设置测试键")
    path=clean(session.game/"options.txt")
    check(sha(path)==session.meta["options_hash"],"重演前游戏选项发生变化")
    with path.open("a",encoding="utf8") as f:f.write("key_key.sneak:key.keyboard.y\n")
    session.save(options_hash=sha(path))
    return {"sneak":"key.keyboard.y"}


def checked(actions):
    check(isinstance(actions,list) and len(actions)<=7 and all(isinstance(key,str) and key in VKEYS for key in actions)
          and len(set(actions))==len(actions),"动作只能包含七种已知移动意图")
    return sorted(actions)


def select(rows,first=None,limit=160):
    check(isinstance(limit,int) and 1<=limit<=160,"重演长度限 1–160 刻")
    check(first is None or isinstance(first,int) and first>=0,"起点为非负游戏刻")
    start=first
    selected=[]
    for r in rows:
        if r["actor"]!="player":continue
        t=r["tick"]
        check(type(t) is int and t>=0,"游戏刻编号无效")
        if first is not None and t<first:continue
        keys=checked(r.get("actions"))
        if start is None:
            if not keys:continue
            start=t
        check(t==start+len(selected),"重演片段有缺刻，拒绝猜测输入")
        selected.append(keys)
        if len(selected)==limit:break
    check(any(selected),"片段内没有可重演的移动意图")
    return {"first":start,"frames":selected}


def plan(a):
    s=Plain(a.replay)
    check(a.trace and not a.walk and s.meta.get("trace") and not s.attached and s.meta["phase"]=="CLOSED" and not s.live(),
          "只从已经结束的隔离轨迹局重演，需要 --trace，不能与 --walk 共用")
    check(a.seat==s.meta.get("seat"),"重演须明确选择与源记录相同的乘坐场景")
    return {**select(records(s.root/"motion.jsonl"),a.from_tick,a.ticks),"minecraft":s.meta["minecraft"]}


def play(plan,send):
    frames=plan["frames"]
    check(isinstance(frames,list) and 1<=len(frames)<=160,"输入长度无效")
    commands=[set(checked(keys)) for keys in frames]
    held=set()
    try:
        t0=time.monotonic()
        for i,current in enumerate(commands):
            delay=t0+.05*i-time.monotonic()
            check(delay>-.5,"重演调度超时，停止发送")
            if delay>0:time.sleep(delay)
            for name in sorted(held-current):
                send(VKEYS[name],False)
                held.remove(name)
            for name in sorted(current-held):
                send(VKEYS[name],True)
                held.add(name)
        time.sleep(max(0,t0+.05*len(commands)-time.monotonic()))
    finally:
        for name in sorted(held):send(VKEYS[name],False)


def comparison(plan,rows):
    def crop(seq):
        start=next((i for i,x in enumerate(seq) if x),len(seq))
        stop=next((i+1 for i in range(len(seq)-1,-1,-1) if seq[i]),0)
        return seq[start:stop]
    expected=crop(plan["frames"])
    players=[r for r in rows if r["actor"]=="player"]
    actual=crop([checked(r.get("actions")) for r in players])
    gaps=sum(b["tick"]!=a["tick"]+1 for a,b in zip(players,players[1:]))
    missing=sorted(set(k for keys in expected for k in keys)-set(k for keys in actual for k in keys))
    different=[i for i in range(max(len(expected),len(actual))) if i>=min(len(expected),len(actual)) or expected[i]!=actual[i]]
    return {"sourceFirstTick":plan["first"],"requestedTicks":len(plan["frames"]),"sourceActiveSpan":len(expected),
            "observedActiveSpan":len(actual),"mismatchedTicks":len(different),
            "firstDifference":different[0] if different else None,"discontinuities":gaps,
            "missingActions":missing,"sameActions":not different and not gaps,"timing":"wall-clock-50ms"}
