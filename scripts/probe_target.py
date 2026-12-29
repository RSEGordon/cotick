"""Resolve only requested methods against the user's actual client and Fabric mod. No class loading."""
from __future__ import annotations
import hashlib
from contextlib import nullcontext
import os
from pathlib import Path
import re
import struct
import zipfile
import plain_launch
import runtime
from runtime import check, clean, sha

# Name, dev/runtime names for named jars, intermediary names for older releases, exact JVM descriptor.
RECIPES = {
    "client": ("net.minecraft.client.Minecraft","tick","net.minecraft.class_310","method_1574","()V"),
    "frame": ("net.minecraft.client.Minecraft","runTick","net.minecraft.class_310","method_1523","(Z)V"),
    "server": ("net.minecraft.client.server.IntegratedServer","tickServer","net.minecraft.class_1132",
               "method_3748","(Ljava/util/function/BooleanSupplier;)V"),
}
LABEL = r"[a-z][a-z0-9_]{0,31}"
CLASS = r"[a-zA-Z_$][a-zA-Z0-9_$]*(?:\.[a-zA-Z_$][a-zA-Z0-9_$]*)*"
HOOK = re.compile(f"({LABEL})=({CLASS})#"+r"([a-zA-Z_$][a-zA-Z0-9_$]*)(\([A-Za-z0-9_/;$\[]*\)[A-Za-z0-9_/;$\[]+)")


def methods(jar, owner):
    """Read the class file's method table only. Never initialize the target classes."""
    check(re.fullmatch(CLASS,owner),"需要 Java 完整类名")
    with (nullcontext(jar) if isinstance(jar,zipfile.ZipFile) else zipfile.ZipFile(jar)) as z:
        name = owner.replace(".","/")+".class"
        check(name in z.NameToInfo,f"目标 JAR 没有 {owner}，先用 probe inspect 核对类名")
        check(z.getinfo(name).file_size <= 8*1024**2,"目标 class 太大")
        data = z.read(name)
    at = 0
    def take(n):
        nonlocal at
        at += n
        check(at<=len(data),"不完整的 class")
        return data[at-n:at]
    def u2():
        return struct.unpack(">H",take(2))[0]
    check(take(4)==b"\xca\xfe\xba\xbe","无效的 class")
    take(4)
    count = u2()
    pool = {}
    i = 1
    sizes = {3:4,4:4,5:8,6:8,7:2,8:2,9:4,10:4,11:4,12:4,15:3,16:2,17:4,18:4,19:2,20:2}
    while i<count:
        tag = take(1)[0]
        if tag==1:
            pool[i] = take(u2()).decode("utf8","replace")
        else:
            check(tag in sizes,"未知 class 格式")
            take(sizes[tag])
        i += 2 if tag in (5,6) else 1
    take(6)
    take(2*u2())
    result = []
    for group in ("fields","methods"):
        for _ in range(u2()):
            flags, n, desc = u2(),u2(),u2()
            if group=="methods" and not flags & (0x0100|0x0400|0x0040) and not pool[n].startswith("<"):
                result.append((pool[n],pool[desc],bool(flags&8)))
            for _ in range(u2()):
                take(2)
                take(struct.unpack(">I",take(4))[0])
    return result


def inspect(jar, owner=None, find="", limit=12):
    jar = clean(jar)
    check(1<=limit<=48,"--limit 范围 1–48")
    kind = "methods"
    partial = False
    if owner:
        items = [owner+"#"+n+d for n,d,_ in methods(jar,owner) if find.lower() in n.lower()]
    else:
        with zipfile.ZipFile(jar) as z:
            classes = [n[:-6].replace("/",".") for n in z.namelist() if n.endswith(".class")
                       and not n.startswith("META-INF/") and re.fullmatch(CLASS,n[:-6].replace("/","."))]
            kind = "classes"
            items = [n for n in classes if find.lower() in n.lower()]
            if find and not items:
                kind = "methods"
                total = 0
                for i,cls in enumerate(classes):
                    size = z.getinfo(cls.replace(".","/")+".class").file_size
                    total += size
                    if i>=2048 or total>64*1024**2 or size>8*1024**2:
                        partial = True
                        break
                    items += [cls+"#"+n+d for n,d,_ in methods(z,cls) if find.lower() in n.lower()]
    items.sort()
    return {"kind":kind,"matches":len(items),"items":items[:limit],"truncated":len(items)>limit,"partialScan":partial}


def resolve(jar, owner, name, desc):
    options = methods(jar,owner)
    exact = [s for n,d,s in options if n==name and d==desc]
    candidates = [n+d for n,d,_ in options if n==name][:4] or [n+d for n,d,_ in options if d==desc][:4]
    check(len(exact)==1,f"未命中唯一可执行方法 {owner}#{name}{desc}，未编译。候选 {candidates}")
    return exact[0]


def mappings(lib, signals):
    owners = {RECIPES[s][2].replace(".","/") for s in signals}
    names = {RECIPES[s][3] for s in signals}
    classes, funcs = {}, {}
    with zipfile.ZipFile(lib) as z, z.open("mappings/mappings.tiny") as f:
        check(f.readline().strip()==b"v1\tofficial\tintermediary","未知映射格式，先核对本机 Tiny 命名空间")
        for line in f:
            row = line.rstrip(b"\r\n").split(b"\t")
            if row[0]==b"CLASS" and len(row)==3 and row[2].decode() in owners:
                classes[row[2].decode()] = row[1].decode().replace("/",".")
            elif row[0]==b"METHOD" and len(row)==5 and row[4].decode() in names:
                funcs[row[4].decode(),row[2].decode()] = row[3].decode()
    return classes, funcs


def targets(game, libs, signals, hooks, target):
    check(0<len(signals)+len(hooks)<=12,"明确选择 1–12 个信号，例 --signals server 或 --target ... --hook ...")
    check(set(signals)<=RECIPES.keys(),"支持 client,frame,server；目标 Mod 用 --hook")
    check(bool(hooks)==bool(target),"自定义方法需同时指定 --target 和 --hook")
    with zipfile.ZipFile(game) as z:
        named = "net/minecraft/client/Minecraft.class" in z.namelist()
    if not named and signals:
        tiny = [p for p in libs if p.name.startswith("intermediary-")]
        check(len(tiny)==1,"缺少唯一的本机 intermediary 映射")
        classes, funcs = mappings(tiny[0],signals)
    result = []
    for label in signals:
        owner,name,inter,method,desc = RECIPES[label]
        if named:
            static = resolve(game,owner,name,desc)
        else:
            raw = classes.get(inter.replace(".","/"))
            obf = funcs.get((method,desc))
            check(raw and obf,f"找不到 {label} 对应的本机映射，未编译")
            static = resolve(game,raw,obf,desc)
            owner,name = inter,method
        result.append(dict(label=label,owner=owner,name=name,desc=desc,static=static))
    for hook in hooks:
        match = HOOK.fullmatch(hook)
        check(match,"--hook 格式示例 roll=demo.Flight#tick()V，需要完整 JVM 描述符")
        label,owner,name,desc = match.groups()
        check(label not in RECIPES and not owner.startswith(("net.minecraft.","java.","org.spongepowered.")),
              "自定义信号须使用独立的标签和目标 Mod 的类")
        static = resolve(target,owner,name,desc)
        result.append(dict(label=label,owner=owner,name=name,desc=desc,static=static))
    check(len({h["label"] for h in result})==len(result)==len({(h["owner"],h["name"],h["desc"]) for h in result}),
          "标签和目标方法均不可重复")
    return "named" if named else "intermediary",result


def environment(instance, jdk, signals, hooks, target=None):
    meta,cp = plain_launch.layout(instance,jdk,verify=True,fabric=True)
    libs = [Path(x) for x in cp.split(os.pathsep)]
    compiler = Path(meta["java"])/"bin/javac.exe"
    check(compiler.is_file(),"需要对应版本的完整 JDK，缺少 javac")
    check(any(p.name.startswith("sponge-mixin-") for p in libs),"本机没有找到 Sponge Mixin")
    loader = next(p.stem.removeprefix("fabric-loader-") for p in libs if p.name.startswith("fabric-loader-"))
    check(re.fullmatch(r"\d+\.\d+\.\d+",loader),"请使用稳定版 Fabric Loader")
    check(meta["java_major"] in (17,21,25),"未知 JDK 版本，先用脚本观察")
    extra = None
    if target:
        target = clean(target)
        extra = runtime.inspect_mod(target)
        check(extra["id"] not in runtime.PROBE_IDS|{"cotick_local","aero_lab","aero_lab_pad"} and
              re.fullmatch("[a-z][a-z0-9_-]{1,63}",extra["id"]),"不是可用的待测 Fabric Mod")
        check(";" not in str(target),"类路径不能含分号")
    namespace,points = targets(libs[-1],libs,signals,hooks,target)
    manifest = {"schema":1,"instance":meta["source"],"jdk":meta["java"],"minecraft":meta["minecraft"],
                "java":meta["java_major"],"fabric":loader,"namespace":namespace,"signals":signals,
                "hooks":hooks,"target":str(target) if target else None,"mod":extra,"points":points,
                "client_sha256":meta["game_sha256"],
                "classpath_sha256":hashlib.sha256("".join(map(sha,libs)).encode()).hexdigest()}
    return manifest,cp+(os.pathsep+str(target) if target else "")
