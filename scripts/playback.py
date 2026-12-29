"""Extract a bounded tape of observed game inputs. Rebuild and compare only local lab runs."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import math
import re
import secrets
import time
import runtime
from runtime import check,clean,save,sha
from control import Session,now_ms
from observe import between,events_for,emit,speed,server_stats,handoff_spans
from incidents import diagnostics,RATE,config_hashes

BASE={"key."+n for n in "forward back left right jump sneak sprint use attack togglePerspective swapOffhand".split()}
BASE.update(f"key.hotbar.{i}" for i in range(1,10))


def allowed(name,extra):
    return (name in BASE or name in extra or
        bool(re.fullmatch(r"key\.(mcoo_like_jagger|flymetothemcoo)\.[a-z0-9_]+",name)))


def subject(r):
    return r.get("vehicle",r.get("player"))


def angle(a,b):
    return abs((a-b+180)%360-180)


def start_state(row):
    return {k:row[k] for k in ("player","vehicle","flyme","item","dim","game","tick","ms") if k in row}


@dataclass
class Tape:
    summary: dict
    frames: list
    rows: list
    setup: dict


def select(s,ordinal):
    events=list(events_for(s))
    spans=handoff_spans(events)
    check(spans and 0<=ordinal<=len(spans),"没有匹配的接手段，使用 events 核实")
    entry,leave=spans[ordinal-1]
    check(leave or not s.live(),"本段还在真人操作中，不提前重演")
    end=leave["ms"] if leave else s.latest()["ms"]
    rows=[r for r in between(s,entry["ms"],end) if r["mode"]=="USER"]
    check(0<len(rows)<=3600,"一次支持 1–3600 个客户端刻，建议单次复现不超过三分钟")
    check(all(b["tick"]==a["tick"]+1 for a,b in zip(rows,rows[1:])) and
          rows[0]["tick"]-entry["tick"] in (0,1) and
          (not leave or leave["tick"]-rows[-1]["tick"] in (0,1)),"采样缺刻或已轮换，不能当成连续的操作")
    check(all(r.get("ready") and not r.get("paused") and not r.get("screen") and not r.get("overlay")
              and not r.get("action") and r.get("player") for r in rows),"包含菜单、暂停、自动动作或非游戏画面，先分段重录")
    check(all(r.get("dim")==rows[0].get("dim") for r in rows),"跨维度的片段无法在单一场景重建")
    requests=[e for e in events if e["kind"]=="vehicle-request" and e["ms"]<=entry["ms"]]
    seat=requests[-1] if rows[0].get("vehicle") and requests else None
    prior=between(s,entry["ms"]-1500,entry["ms"]-1)
    initial=start_state(prior[-1] if prior and prior[-1].get("player") and
                        bool(prior[-1].get("vehicle"))==bool(rows[0].get("vehicle")) else rows[0])
    for name in ("player","vehicle"):
        if name in entry: initial[name]=entry[name]
    setup={"initial":initial,"seat":seat["note"] if seat else None,"origin":None}
    if seat:
        origin=seat.get("player")
        if not origin:
            before=between(s,seat["ms"]-1000,seat["ms"]+75)
            origin=next((r.get("player") for r in reversed(before) if not r.get("vehicle")),None)
        setup["origin"]=origin
    elif not rows[0].get("vehicle"): setup["origin"]=initial["player"]
    return rows,setup,ordinal or len(spans)


def extract(s,ordinal=0,keys_only=False,extra=()):
    rows,setup,idx=select(s,ordinal)
    frames=[]
    omitted=set()
    issues=set()
    prev_down=set()
    prev_click={}
    extra=set(extra)|set(s.meta.get("replay_binds",[]))
    for row in rows:
        frame=row.get("input")
        if not frame:
            issues.add("missing-play-input")
            frame={}
        if frame.get("pad",{}).get("connected"): issues.add("gamepad-axes-are-observation-only")
        if frame.get("overflow"): issues.add("mouse-buffer-overflow")
        if frame.get("wheel"): issues.add("wheel-is-observation-only")
        if frame.get("sensitivity",.5)!=.5: issues.add("nondefault-sensitivity")
        down={k for k in frame.get("down",row.get("keys",[])) if not k.startswith("key.debug.")}
        clicks={k:n for k,n in frame.get("clicks",{}).items() if not k.startswith("key.debug.")}
        press=[]
        # Some mods leave clickCount nonzero for a held mapping. Never turn that into an extra press every tick.
        for k,count in clicks.items():
            delta=max(0,count-prev_click.get(k,0))
            if delta>8: issues.add("excessive-clicks")
            press.extend([k]*min(delta,8))
        for name in sorted(down-prev_down):
            if name not in press: press.append(name)
        omitted.update(k for k in [*down,*press] if not allowed(k,extra))
        mouse=[] if keys_only else [[x[0],x[1]] for x in frame.get("mouse",[])]
        check(len(mouse)<=128 and all(math.isfinite(v) and abs(v)<=8192 for pair in mouse for v in pair),"鼠标增量越界")
        # A consumed look sample proves virtual grab at that instant, even if it was released by tick end.
        frames.append(dict(down=sorted(down-omitted),press=[k for k in press if k not in omitted],mouse=mouse,
                           grab=bool(mouse or row.get("grabbed",True))))
        prev_down,prev_click=down,clicks
    if omitted: issues.add("outside-binding-list")
    check(keys_only or not issues,"无法完整重演 "+str(sorted(issues))+" "+str(sorted(omitted))+
          "，可明确选择 --keys-only 做近似按键对照，或用 --replay-bind 指定已确认的额外玩法键")
    if keys_only: issues.add("keys-only")
    check(all(len(f["press"])<=48 and len(f["down"])<=48 for f in frames),"同一刻的按键数量超限")
    fingerprint=hashlib.sha256(json.dumps(frames,separators=(",",":"),sort_keys=True).encode()).hexdigest()
    summary=dict(handoff_index=idx,source_ticks=[rows[0]["tick"],rows[-1]["tick"]],frames=len(frames),
        bindings=dict(Counter(k for f in frames for k in f["down"])),mouse_samples=sum(len(f["mouse"]) for f in frames),
        mouse_buttons=sum(len(r.get("input",{}).get("buttons",[])) for r in rows),
        virtual_grab_ticks=sum(f["grab"] for f in frames),
        clicks=sum(len(f["press"]) for f in frames),omitted=sorted(omitted),limitations=sorted(issues),
        input_sha256=fingerprint,seat=setup["seat"],initial=setup["initial"],origin=setup["origin"])
    return Tape(summary,frames,rows,setup)


def environment_diff(source,target):
    a,b=source.meta,target.meta
    fields=("minecraft","game_sha256","loader","lib_sha256","packs","config_inputs","options_sha256","world_hash",
            "world_seed","scene","size","fps","flyme_dev","hotkeys")
    changed=[k for k in fields if k in a and a[k]!=b.get(k)]
    missing=[k for k in ("lib_sha256","config_inputs","options_sha256") if k not in a]
    left={m["id"]:m["sha256"] for m in a["mods"]}
    right={m["id"]:m["sha256"] for m in b["mods"]}
    mods=sorted(k for k in left.keys()|right.keys() if left.get(k)!=right.get(k))
    conf1,conf2=config_hashes(source.root),config_hashes(target.root)
    return dict(changed=changed,unknown_baseline=missing,changed_mods=mods,
                config_file_differences=sorted(k for k in conf1.keys()|conf2.keys() if conf1.get(k)!=conf2.get(k)))


def initial_match(tape,state):
    expected=tape.setup["initial"]
    check(state and state.get("mode")=="AGENT" and state.get("ready") and not state.get("action")
        and state.get("fresh") and state.get("virtual") and not state.get("visible"),"目标局未就绪、非后台或仍在执行动作")
    check(expected.get("dim")==state.get("dim") and "player" in state and
        ("vehicle" in expected)==("vehicle" in state) and subject(expected)["type"]==subject(state)["type"],
        "场景、维度或载具类型不符，未重演")
    a,b=subject(expected),subject(state)
    fa,fb=expected.get("flyme",a),state.get("flyme",b)
    delta=dict(position=round(math.dist(a["pos"],b["pos"]),5),yaw=round(angle(fa["yaw"],fb["yaw"]),3),
        pitch=round(angle(fa["pitch"],fb["pitch"]),3),roll=round(angle(fa.get("roll",0),fb.get("roll",0)),3),
        speed=round(abs((speed(expected) or 0)-(speed(state) or 0)),3))
    delta["matched"]=delta["position"]<=.1 and max(delta[k] for k in ("yaw","pitch","roll"))<=1 and delta["speed"]<.5
    return delta


def enqueue(s,tape,allow_offset=False):
    state=s.status()
    initial=initial_match(tape,state)
    check(initial["matched"] or allow_offset,"初始位置、速度或姿态不匹配 "+str(initial)+"。重建场景或明确选择 --allow-offset 做相对对照")
    key=secrets.token_hex(16)
    obj=dict(session=s.token,id=key,epoch=state["epoch"],frames=tape.frames,holdEnd=True)
    tape_dir=clean(s.bus/"tapes")
    check(tape_dir.is_dir(),"需使用 3.0 目标端")
    text=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    check(len(text.encode())<=4194304,"输入序列太大")
    with (tape_dir/(key+".json")).open("x",encoding="utf-8") as file: file.write(text)
    ack=s.send("replay",timeout=10,tape=key)["ack"]
    record=dict(ack=ack,tape=tape.summary,alignment=initial,before=start_state(state))
    save(s.bus/("replay-"+ack["id"]+".json"),record)
    return record


def wait(s,record):
    ack=record["ack"]
    end=time.monotonic()+max(30,record["tape"]["frames"]*.13+15)
    while time.monotonic()<end:
        row=s.latest()
        if not s.live(): return "exited"
        if not row or row["tick"]<ack["tick"]:
            time.sleep(.08)
            continue
        if row["epoch"]!=ack["epoch"] or row["mode"]!="AGENT": return "ownership-changed"
        if row.get("action")!=ack["id"]:
            for e in reversed(list(events_for(s))):
                if e["kind"] in ("completed","interrupted") and e["note"].startswith(ack["id"]+" "):
                    if e["kind"]=="interrupted": return "interrupted"
                    monitor=s.observer()
                    if s.frozen(row) and (not monitor.get("online") or monitor.get("hold",{}).get("stable")):
                        return "completed"
                    if monitor.get("hold",{}).get("duration_ms",0)>2000: return "hold-drift"
        time.sleep(.11)
    return "unknown-timeout"


def stats(s,rows):
    start,end=rows[0]["ms"],rows[-1]["ms"]
    gaps=[r for r in rows if r.get("dtMs",0)>=s.meta.get("gap_ms",200)]
    frames=[r for r in rows if r.get("maxFrameMs",0)>=s.meta.get("gap_ms",200)]
    logs=list(diagnostics(s,start,end))
    return dict(ticks=len(rows),duration_ms=end-start,first=rows[0]["tick"],last=rows[-1]["tick"],
        max_speed=round(max((speed(r) or 0 for r in rows),default=0),4) if any(r.get("flyme") for r in rows) else None,
        max_roll=round(max((abs(r.get("flyme",{}).get("roll",0)) for r in rows),default=0),3) if any(r.get("flyme") for r in rows) else None,
        long_ticks=len(gaps),long_frames=len(frames),rate_control=sum(bool(RATE.search(r["message"])) for r in logs),
        log_errors=sum(r["level"] in ("ERROR","FATAL") for r in logs),
        worst_tick_ms=round(max(r.get("dtMs",0) for r in rows),2),
        worst_frame_ms=round(max(r.get("maxFrameMs",0) for r in rows),2),
        server_stream=server_stats(rows,between(s,start,end,"server")))


def compare(source,target,tape,record=None):
    if not record:
        ev=next((e for e in reversed(list(events_for(target))) if e["kind"]=="replay"),None)
        check(ev,"尚无重演记录")
        uid=ev["note"].split()[0]
        check(re.fullmatch("[a-f0-9]{32}",uid),"无效的重演编号")
        record=runtime.jsonfile(clean(target.bus/("replay-"+uid+".json")))
    check(tape.summary["input_sha256"]==record["tape"]["input_sha256"],"对照输入指纹不符，请检查 --handoff-index 或 --keys-only")
    uid=record["ack"]["id"]
    actual=[r for r in between(target,record["ack"]["ms"]-1000,target.latest()["ms"]) if r.get("action")==uid]
    check(actual,"没有目标重演样本")
    source_rows=tape.rows
    aligned=[(source_rows[r["replayIndex"]],r) for r in actual if 0<=r.get("replayIndex",-1)<len(source_rows)]
    full=[r.get("replayIndex") for r in actual]==list(range(len(source_rows)))
    delta=[]
    for a,b in aligned:
        if not subject(b): continue
        i=b["replayIndex"]
        x,y=subject(a),subject(b)
        expected=tape.frames[i]
        fa,fb=a.get("flyme",x),b.get("flyme",y)
        d=math.dist(x["pos"],y["pos"])
        local=math.dist([v-s for v,s in zip(x["pos"],subject(tape.setup["initial"])["pos"])],
                        [v-s for v,s in zip(y["pos"],subject(record["before"])["pos"])])
        delta.append(dict(index=i,source_tick=a["tick"],replay_tick=b["tick"],distance=round(d,4),
            displacement_error=round(local,4),yaw=round(angle(fa["yaw"],fb["yaw"]),3),
            pitch=round(angle(fa["pitch"],fb["pitch"]),3),roll=round(angle(fa.get("roll",0),fb.get("roll",0)),3),
            key_difference=sorted(set(expected["down"])^{k for k in b.get("keys",[]) if not k.startswith("key.debug.")}),
            grab_difference=expected["grab"]!=b.get("grabbed"),
            original_speed=speed(a),replay_speed=speed(b),original_roll=fa.get("roll"),replay_roll=fb.get("roll"),
            original_position=x["pos"],replay_position=y["pos"],keys=expected["down"],
            speed_error=round(abs(speed(a)-speed(b)),4) if speed(a)!=None and speed(b)!=None else None,
            original_gap=round(a.get("dtMs",0),2),replay_gap=round(b.get("dtMs",0),2)))
    check(delta,"缺少同时有实体状态的样本")
    first=next((v for v in delta if v["displacement_error"]>.5 or max(v[k] for k in ("yaw","pitch","roll"))>3),None)
    source_summary=stats(source,source_rows)
    replay_summary=stats(target,actual)
    comparison=dict(input_sha256=tape.summary["input_sha256"],limitations=tape.summary["limitations"],
        alignment=record["alignment"],environment=environment_diff(source,target),
        source=source_summary,replay=replay_summary,all_inputs_dispatched=full,
        comparable_ticks=len(delta),post_tick_key_differences=sum(bool(d["key_difference"]) for d in delta),
        grab_differences=sum(d["grab_difference"] for d in delta),
        max_position_error=max(v["distance"] for v in delta),
        max_displacement_error=max(v["displacement_error"] for v in delta),
        end_displacement_error=delta[-1]["displacement_error"],
        first_divergence=first,thresholds={"displacement_blocks":.5,"angle_deg":3},
        interpretation="按输入序号对齐。比较动作后的状态，服务端更新和渲染相位可能不同。是否修复须另按目标断言判断。")
    return comparison,delta


def render(source,target,comparison,delta,path):
    def mods(s): return {r["id"]:r["version"] for r in s.meta["mods"]}
    data=dict(summary=comparison,rows=delta,old=mods(source),new=mods(target),game=target.meta["minecraft"])
    text=json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    text=text.replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    template=(runtime.ROOT/"assets/comparison.html").read_text(encoding="utf-8")
    with path.open("x",encoding="utf-8") as f: f.write(template.replace("{{COMPARE_DATA}}",text))
    return str(path.resolve())


def replay(s,source,tape,allow_offset=False,html=None):
    record=enqueue(s,tape,allow_offset)
    emit({"replay_started":record["ack"],"ticks":len(tape.frames),"alignment":record["alignment"]})
    outcome=wait(s,record)
    result=dict(outcome=outcome,verified=False)
    if outcome=="completed":
        comparison,delta=compare(source,s,tape,record)
        path=s.root/("comparison-"+record["ack"]["id"]+".json")
        save(path,dict(summary=comparison,by_tick=delta))
        result.update(verified=comparison["all_inputs_dispatched"],comparison=comparison,report=str(path))
        if html: result["html"]=render(source,s,comparison,delta,html)
    return result


def trusted_file(folder,info):
    name=info["file"]
    check(name and Path(name).name==name and name not in (".","..") and ":" not in name,"出现非本局文件名")
    p=clean(folder/name)
    check(p.is_file() and sha(p)==info["sha256"],"文件已变动或丢失 "+name)
    return p


def reconstruction(s,tape,a):
    m=s.meta
    check(m["scene"] in ("flat","copy"),"从菜单选择的世界没有可验证的基线")
    check((m["scene"]=="copy")==bool(a.world),"存档副本需要用 --world 指定关闭且未改变的基线世界")
    check(m["scene"]!="copy" or m.get("world_hash"),"旧局没有存档指纹，不能自动复建")
    check("vehicle" not in tape.setup["initial"] or tape.setup["seat"] or m["scene"]=="copy","没有载具准备事件，请新开测试局就位后使用 replay")
    replacements={}
    for jar in a.replace:
        mid=runtime.inspect_mod(jar)["id"]
        check(mid not in replacements and mid not in runtime.PROBE_IDS and mid in {r["id"] for r in m["mods"]},
              "替换包必须是原有目标 Mod 的唯一同 ID 构建")
        replacements[mid]=jar
    mods=[]
    expected_mods=[]  # User-supplied targets only. The pinned local bridge is verified separately.
    for rec in m["mods"]:
        if rec["id"] in runtime.PROBE_IDS: continue
        mod=replacements.get(rec["id"])
        if mod is None: mod=trusted_file(s.root/"mods",rec)
        mods.append(mod)
        expected_mods.append(runtime.inspect_mod(mod))
    packs=[trusted_file(s.root/"config/flymetothemcoo/packs",r) for r in m["packs"]]
    configs=[trusted_file(s.bus/"baseline",r) for r in m.get("config_inputs",[])]
    src=clean(m["source"])
    sandbox=m.get("source_kind")=="sandbox" or "source_kind" not in m and (src/"lib/minecraft-26.2.jar").is_file()
    expect={k:m[k] for k in ("minecraft","dataVersion","loader","lib_sha256","game_sha256","options_sha256",
                              "config_inputs","packs","world_seed") if k in m}
    expect["mods"]=expected_mods
    return SimpleNamespace(jdk=clean(m["java"]),sandbox=src if sandbox else None,instance=None if sandbox else src,
        mod=mods,pack=packs,config=configs,run=a.target,menu=False,world=a.world,flyme_dev=m["flyme_dev"],
        no_hotkeys=not m["hotkeys"],gamepad=None,no_hud=not m.get("hud",True),no_captures=True,
        idle=m["idle"],size=m["size"],fps=m["fps"],on_return="hold",gap_ms=m.get("gap_ms",200),
        replay_bind=sorted(set(m.get("replay_binds",[]))|set(a.replay_bind)),retest=True,
        isolated_guest=getattr(a,"isolated_guest",False),expected_world=m.get("world_hash"),expected_inputs=expect)


def setup_scene(target,tape,timeout):
    state=target.wait_ready(timeout)
    check(state.get("epoch")==0 and state["mode"]=="AGENT","已发生交接，停止自动准备")
    origin=tape.setup["origin"]
    if target.meta["scene"]=="flat" and origin:
        pose=[*origin["pos"],origin["yaw"],origin["pitch"]]
        ack=target.send("origin",pose=pose)["ack"]
        end=time.monotonic()+6
        while time.monotonic()<end:
            row=target.latest()
            check(row["mode"]=="AGENT" and row["epoch"]==0,"用户已接手，停止自动准备")
            if row["tick"]>ack["tick"]+3 and all(p and math.dist(p["pos"],origin["pos"])<.08
                and angle(p["yaw"],origin["yaw"])<.5 and angle(p["pitch"],origin["pitch"])<.5
                for p in [row.get("player"),row.get("server",{}).get("player")]): break
            time.sleep(.08)
        else: raise ValueError("未能在新建平坦世界核实两端的起点")
    if tape.setup["seat"] and not state.get("vehicle"):
        result=target.send("vehicle",vehicle=tape.setup["seat"])
        check(result["verified"],"未核实两端已坐上请求的载具")
    time.sleep(.35)
    check(target.latest()["epoch"]==0,"准备过程中发生交接，取消自动重演")


def retest(s,tape,a):
    args=reconstruction(s,tape,a)
    info=runtime.prepare(args)
    emit({"target":info["run"],"pid":info["pid"],"monitor_ready":info["monitor_ready"],"seat":tape.setup["seat"]})
    target=Session(a.target)
    result={}
    try:
        setup_scene(target,tape,a.timeout)
        result=replay(target,s,tape,a.allow_offset,a.html)
    finally:
        row=target.latest() or {}
        # Never reclaim or stop a target whose ownership changed, even if the user returned it.
        if not a.keep and target.live() and row.get("mode")=="AGENT" and row.get("epoch")==0:
            try:
                result["shutdown"]=target.send("stop")
                if not result["shutdown"]["verified"]: result["verified"]=False
            except (OSError,ValueError) as e:
                emit({"retained":str(target.root),"stop_error":str(e)})
                result["verified"]=False
        else:
            result["retained"]=str(target.root)
    return result
