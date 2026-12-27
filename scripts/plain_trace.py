"""Opt-in vanilla data pack. Only generate in a fresh local test world, never a copy or an existing client."""
from __future__ import annotations
import json
import math
import re
from pathlib import Path
from runtime import check,save

COLUMNS=("x","y","z","vx","vy","vz","yaw","pitch")
INPUTS=("forward","backward","left","right","jump","sneak","sprint")
NUMBER=re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?[fFdD]?")


def install(world,meta):
    check(meta["scene"]=="flat" and meta.get("trace") and re.fullmatch(r"[a-f0-9]{16}",meta["trace"]),
          "数据包仅用于新建隔离超平坦世界")
    pack=world/"datapacks/cotick_trace"
    tags=pack/"data/minecraft/tags/function"
    fn=pack/"data/cotick/function"
    tags.mkdir(parents=True)
    fn.mkdir(parents=True)
    major,minor=meta['pack_version']
    info={"description":"CoTick local motion trace (single-player test world only)"}
    if major>=88:info.update(min_format=[major,minor],max_format=[major,minor])
    else:info["pack_format"]=major
    save(pack/"pack.mcmeta",{"pack":info})
    save(tags/"tick.json",{"values":["cotick:tick"]})
    def write(name,lines):
        (fn/(name+".mcfunction")).write_text("\n".join(lines)+"\n",encoding="ascii")
    # Suppress the entire function if the world is ever opened to another player.
    write("tick",["execute unless entity @a[name=!CoTick] as @a[name=CoTick,limit=1] at @s run function cotick:sample"])
    steps=[]
    seat=meta.get("seat")
    if seat:
        if seat=="minecraft:minecart":
            setup=['summon minecraft:minecart ~ ~ ~ {Tags:["cotick_test"]}',
                   'ride @s mount @e[type=minecraft:minecart,tag=cotick_test,sort=nearest,limit=1,distance=..3]']
        else:
            check(meta.get('flyme_dev') and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+",seat),"仅支持原版矿车或显式的 FlyMe 开发载具 ID")
            setup=["flymetothemcoo proxy def "+seat]
        write("setup",["tag @s add cotick_ready",*setup])
        steps.append("execute unless entity @s[tag=cotick_ready] run function cotick:setup")
    steps+=["function cotick:player with entity @s","execute on vehicle run function cotick:vehicle with entity @s"]
    write("sample",steps)
    for role in ("player","vehicle"):
        commands=["$data modify storage cotick:trace sample set value {pos:$(Pos),motion:$(Motion),rot:$(Rotation),ground:$(OnGround)}",
                  "execute store result storage cotick:trace sample.tick int 1 run time query gametime"]
        extra=""
        if role=="player" and meta["minecraft"] in ("1.21.7","1.21.10","1.21.11","26.2"):
            predicates=fn.parent/"predicate"
            predicates.mkdir()
            commands.append("data modify storage cotick:trace sample.keys set value [0,0,0,0,0,0,0]")
            for i,name in enumerate(INPUTS):
                player={"input":{name:True}}
                pred={"minecraft:type_specific/player":player} if meta["minecraft"]=="26.2" else {"type_specific":{"type":"minecraft:player",**player}}
                save(predicates/(name+".json"),{"condition":"minecraft:entity_properties","entity":"this","predicate":pred})
                commands.append(f"execute store success storage cotick:trace sample.keys[{i}] int 1 if predicate cotick:{name}")
            extra="|$(keys)"
        write(role,commands+[f"function cotick:emit_{role} with storage cotick:trace sample"])
        write("emit_"+role,["$say CT-"+meta["trace"]+" "+role+" $(tick) $(pos)|$(motion)|$(rot)|$(ground)"+extra])


def decode(line,nonce,ms):
    """Only parse our numeric records from the local integrated server, never free-form chat."""
    if not nonce or "[Server thread/INFO]" not in line or "[CHAT]" in line or len(line)>850:return None
    marker=" CT-"+nonce+" "
    if line.count(marker)!=1:return None
    fields=line.partition(marker)[2].strip().split(" ",2)
    if len(fields)!=3:return None
    role,tick,values=fields
    if role not in ("player","vehicle") or not re.fullmatch(r"\d{1,10}",tick):return None
    parts=values.split("|")
    if len(parts) not in (4,5) or parts[3] not in ("0","1","0b","1b","true","false"):return None
    fields={}
    if len(parts)==5:
        bits=parts[4].replace(" ","")
        if role!="player" or not re.fullmatch(r"\[[01](?:,[01]){6}\]",bits):return None
        fields["actions"]=[k for k,v in zip(INPUTS,bits[1:-1].split(",")) if v=="1"]
    numbers=[]
    for block,n in zip(parts,(3,3,2)):
        if not block.startswith("[") or not block.endswith("]"):return None
        items=[val.strip() for val in block[1:-1].split(",")]
        if len(items)!=n or not all(NUMBER.fullmatch(item) for item in items):return None
        numbers.extend(float(v.rstrip("dDfF")) for v in items)
    if not all(math.isfinite(v) and abs(v)<=1e10 for v in numbers):return None
    return {"ms":ms,"actor":role,"tick":int(tick),**dict(zip(COLUMNS,numbers)),**fields,
            "ground":parts[3] in ("1","1b","true")}


def summary(rows):
    out={}
    for key in ("player","vehicle"):
        seq=[r for r in rows if r["actor"]==key]
        if not seq:continue
        first,last=seq[0],seq[-1]
        def point(r):return r["x"],r["y"],r["z"]
        pairs=list(zip(seq,seq[1:]))
        out[key]={"samples":len(seq),"firstTick":first["tick"],"lastTick":last["tick"],
             "discontinuities":sum(b["tick"]-a["tick"]!=1 for a,b in pairs),
             "net_blocks":round(math.dist(point(first),point(last)),4),
             "max_step_blocks":round(max((math.dist(point(a),point(b)) for a,b in pairs if b["tick"]==a["tick"]+1),default=0),4)}
        if any("actions" in r for r in seq):
            out[key]["action_ticks"]={k:sum(k in r.get("actions",[]) for r in seq) for k in INPUTS}
    return out
