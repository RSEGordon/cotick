"""Build an isolated vanilla single-player command from a local Mojang or merged Fabric profile."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as wt
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import struct
import subprocess
import time
import zipfile

import runtime
from runtime import check, clean, jsonfile
import winlocal

MAIN = "net.minecraft.client.main.Main"
PLAIN = ".cotick-plain"
SOURCES = (MAIN, "net.fabricmc.loader.impl.launch.knot.KnotClient")
FLAT = {"1.21.1":3955, "1.21.7":4438, "1.21.10":4556, "1.21.11":4671, "26.2":4903}


def jdk_for(major, explicit=None):
    component={17:"gamma",21:"delta",25:"epsilon"}.get(major)
    options = [explicit] if explicit else [
        os.getenv("COTICK_JDK"+str(major)),os.getenv("COTICK_JDK"),os.getenv("JAVA_HOME"),
        Path(shutil.which("java")).parent.parent if shutil.which("java") else None,
        *Path(f"D:/MC/jdk{major}").glob(f"jdk-{major}*"),
        *Path(os.getenv("ProgramFiles","C:/Program Files")).glob(f"Java/jdk-{major}*")]
    if component and not explicit:
        root=Path(os.getenv("APPDATA","."))/".minecraft/runtime"
        options += list(root.glob(f"java-runtime-{component}/*/java-runtime-{component}"))
    for p in filter(None,options):
        d=Path(p).resolve()
        if (d/"bin/java.exe").is_file() and (d/"release").is_file() and re.search(
            rf'(?m)^JAVA_VERSION="{major}(?:\.|")',(d/"release").read_text(encoding='utf-8')):
            return d
    raise ValueError(f"请安装 Java {major}，用 --jdk 指定目录或设置 COTICK_JDK{major}")


def layout(instance, jdk=None, verify=False, fabric=False):
    check(os.name=="nt" and platform.machine().lower() in ("amd64","x86_64"),"客户端控制只支持 Windows x64")
    instance=instance or os.getenv("COTICK_INSTANCE")
    check(instance, "指定 --instance <本机版本目录>，可先运行 plain list")
    source=Path(instance).resolve(strict=True)
    p=jsonfile(source/(source.name+".json"))
    check(p.get("mainClass") in SOURCES and not p.get("inheritsFrom"),"需要完整原版或合并后的 Fabric 版本配置。已有其他客户端请用 plain attach")
    check(not fabric or p["mainClass"]==SOURCES[1],"指定待测 Mod 时需要合并后的 Fabric 版本目录")
    jar=source/(source.name+".jar")
    with zipfile.ZipFile(jar) as z:
        check("net/minecraft/client/main/Main.class" in z.namelist(),"缺少原版客户端入口")
        v=json.loads(z.read("version.json"))
    version=v["id"]
    check(re.fullmatch(r"(?:1\.2[0-9]|2[6-9]\.\d+)(?:\.\d+)?",version) and v.get("stable",True),"仅接受 1.20 起的本地正式版客户端")
    java=int(v.get("java_version",p.get("javaVersion",{}).get("majorVersion",0)))
    check(java in (17,21,25),"未知 Java 版本，请用 plain attach")
    home=jdk_for(java,jdk)
    root=source.parent.parent
    index=str(p.get("assets") or p.get("assetIndex",{}).get("id"))
    check(index.isdigit() and (root/f"assets/indexes/{index}.json").is_file(),"缺少对应资产索引")
    if p.get("assetIndex",{}).get("id"):
        check(str(p["assetIndex"]["id"])==index,"资源索引冲突")
    libraries=[]
    # Never evaluate a launcher's JVM options, javaagents, tweak classes, mod folders or account metadata.
    for spec in p["libraries"]:
        if not runtime.allowed(spec):
            continue
        artifact=spec.get("downloads",{}).get("artifact",{})
        if not fabric and not artifact.get("url","").startswith("https://libraries.minecraft.net/"):
            continue
        name=spec["name"].split(":")[0]
        if not fabric and name.startswith(("net.fabricmc","org.spongepowered","net.minecraftforge","net.neoforged")):
            continue
        lib=runtime.local_lib((root/"libraries").resolve(),spec)
        check(lib.is_file() and lib.stat().st_size==artifact.get("size",lib.stat().st_size),f"原版库缺失或大小不符 {lib.name}")
        if verify and artifact.get("sha1"):
            with lib.open("rb") as f:
                check(hashlib.file_digest(f,"sha1").hexdigest()==artifact['sha1'],f"原版库校验失败 {lib.name}")
        if lib not in libraries: libraries.append(lib)
    check(any(f.name.startswith("lwjgl-glfw-") for f in libraries) and
          any(f.name.startswith("authlib-") for f in libraries),"找不到完整的原版运行库")
    check(all(";" not in str(q) for q in libraries+[jar]),"Java 类路径中不能出现分号")
    if verify and p.get('downloads',{}).get('client',{}).get('sha1'):
        with jar.open("rb") as f:
            check(hashlib.file_digest(f,'sha1').hexdigest()==p['downloads']['client']['sha1'],"客户端文件不匹配")
    if fabric:check(sum(p.name.startswith("fabric-loader-") for p in libraries)==1,"请核实唯一的 Fabric Loader")
    pack=v.get('pack_version',{})
    meta=dict(minecraft=version,data_version=int(v["world_version"]),java_major=java,java=str(home),
              source=str(source),assets=str(root/"assets"),asset_index=index,game_sha256=runtime.sha(jar),
              main=SOURCES[int(fabric)],libraries=len(libraries),flat=FLAT.get(version)==v["world_version"],
              pack_version=[pack.get("data_major",pack.get("data")),pack.get("data_minor",0)])
    return meta,os.pathsep.join(str(x) for x in libraries+[jar])


def discover():
    homes=[Path(os.getenv("APPDATA","."))/".minecraft", Path.home()/"MC/.minecraft"]
    for disk in ("D:/","E:/"):
        homes.extend([Path(disk)/"MC/.minecraft",Path(disk)/Path.home().name/"MC/.minecraft"])
    if os.getenv("COTICK_INSTANCE"):homes.insert(0,Path(os.getenv("COTICK_INSTANCE")).parent.parent)
    results=[]
    for home in dict.fromkeys(h.resolve() for h in homes):
        for source in sorted((home/"versions").glob("*")):
            if not (source/(source.name+'.jar')).is_file() or not (source/(source.name+'.json')).is_file(): continue
            try:
                entry,_=layout(source)
                results.append({k:entry[k] for k in ("source","minecraft","java_major","flat")})
            except (ValueError,OSError,KeyError,zipfile.BadZipFile,TypeError):
                continue
    return results


def _nbt(d):
    """Minimal, uncompressed big endian NBT writer for a new vanilla level only."""
    def text(s):
        blob=s.encode("ascii")
        return struct.pack(">H",len(blob))+blob
    def encode(value):
        if isinstance(value,bool):return 1,bytes([int(value)])
        if isinstance(value,int):return 3,struct.pack(">i",value)
        if isinstance(value,tuple):return 4,struct.pack(">q",value[0])
        if isinstance(value,str):return 8,text(value)
        if isinstance(value,list):
            items=[encode(i) for i in value]
            kind=items[0][0] if items else 0
            check(all(k==kind for k,b in items),"列表类型不一致")
            return 9,struct.pack(">Bi",kind,len(items))+b"".join(b for k,b in items)
        if isinstance(value,dict):
            buf=bytearray()
            for key,item in value.items():
                typ,data=encode(item)
                buf+=bytes([typ])+text(key)+data
            return 10,bytes(buf)+b"\0"
        raise TypeError("unknown tag")
    return b"\x0a\0\0"+encode(d)[1]


def flat_world(path,meta):
    version=meta["minecraft"]; dv=meta['data_version']
    check(FLAT.get(version)==dv,"该版本尚未验证自动建世界，请选 --menu 或明确的已关闭 --world")
    settings={"seed":(26849,), "generate_structures":False, "bonus_chest":False,
              "dimensions":{"minecraft:overworld":{"type":"minecraft:overworld","generator":{"type":"minecraft:flat",
                 "settings":{"biome":"minecraft:plains","features":False,"lakes":False,"structure_overrides":[],
                      "layers":[{"block":"minecraft:"+k,"height":n} for k,n in (("bedrock",1),("dirt",2),("grass_block",1))]}}},
               "minecraft:the_nether":{"type":"minecraft:the_nether","generator":{"type":"minecraft:noise",
                    "settings":"minecraft:nether","biome_source":{"type":"minecraft:multi_noise","preset":"minecraft:nether"}}},
               "minecraft:the_end":{"type":"minecraft:the_end","generator":{"type":"minecraft:noise",
                    "settings":"minecraft:end","biome_source":{"type":"minecraft:the_end"}}}}}
    level={"version":19133,"DataVersion":dv,"LevelName":"CoTick Plain","Version":{"Name":version,"Id":dv,
           "Series":"main","Snapshot":False},"GameType":1,"allowCommands":True,"WasModded":False,
           "initialized":False,"LastPlayed":(int(time.time()*1000),),"Time":(0,)}
    path.mkdir(parents=True)
    def save(p,data):
        with p.open("xb") as stream:stream.write(gzip.compress(_nbt(data),mtime=0))
    if version.startswith("26."):
        level["difficulty_settings"]={"difficulty":"peaceful","hardcore":False,"locked":False}
        f=path/'data/minecraft/world_gen_settings.dat'
        f.parent.mkdir(parents=True)
        save(f,{"data":settings,"DataVersion":dv})
    else:
        level.update(WorldGenSettings=settings,hardcore=False,Difficulty=False,DragonFight={},DataPacks={"Enabled":["vanilla"],"Disabled":[]})
    if meta.get("trace"):
        level["DataPacks"]={"Enabled":["vanilla","file/cotick_trace"],"Disabled":[]}
        import plain_trace
        plain_trace.install(path,meta)
    save(path/'level.dat',{"Data":level})


def prepare(game,instance,jdk=None,world=None,menu=False,size=(1280,720),fps=60,trace=False,seat=None,mods=(),packs=(),flyme_dev=False,probe=None,background=False,defer=False):
    meta,_=layout(instance,jdk,True,bool(mods or probe))
    if defer and meta["flat"] and (Path(meta["java"])/"bin/javac.exe").is_file():
        # A deferred take uses the same guard after back and Alt+Tab.
        background=True
        meta.update(background=True,idle=900,deferred=True)
    check(not (trace or seat) or not (menu or world),"轨迹数据包只能在新建隔离超平坦世界启用")
    check(not seat or trace,"自动就座需要同时启用 --trace")
    jars=[clean(p) for p in mods]
    records=[runtime.inspect_mod(p) for p in jars]
    ids={r["id"] for r in records}
    check(len(ids)==len(jars)==len({p.name.lower() for p in jars}),"发现重复 Mod ID 或文件名")
    check(not ids.intersection(runtime.PROBE_IDS|{"aero_lab","aero_lab_pad","cotick_local"}),"禁止通过 --mod 加载调试探针")
    if probe:
        import preference
        preference.require_full()
        local=clean(probe["jar"])
        rec=runtime.inspect_mod(local)
        check(rec["id"]=="cotick_local" and rec["sha256"]==probe["sha256"] and
              probe["client_sha256"]==meta["game_sha256"] and (not probe["mod"] or probe["mod"] in records)
              and local.name.lower() not in {p.name.lower() for p in jars},"探针、客户端或待测 Mod 不匹配")
        jars.append(local)
        records.append(rec)
        ids.add(rec["id"])
        meta["probe"]={k:probe[k] for k in ("key","sha256","signals")}
    check(not (flyme_dev or packs) or "flymetothemcoo" in ids,"载具包或开发开关需要指定 FlyMe")
    check(not seat or seat=="minecraft:minecart" or flyme_dev and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+",seat),"需要受支持的载具 ID")
    check(len({p.name.lower() for p in packs})==len(packs) and all(p.suffix.lower()==".zip" and zipfile.is_zipfile(p) for p in packs),"只接受文件名互异的载具 ZIP")
    meta.update(scene="copy" if world else "menu" if menu else "flat",trace=secrets.token_hex(8) if trace else None,
                loaded_mods=sorted(ids),inputs=records,seat=seat,flyme_dev=flyme_dev,packs=[])
    game=clean(game)
    check(not game.exists(),"请给新的隔离实例指定空路径")
    check(640<=size[0]<=3840 and 360<=size[1]<=2160 and 20<=fps<=240,"分辨率或帧率超出范围")
    check(not any(q in game.parents for q in (Path(meta['source']).parent.parent,runtime.ROOT)),"不要在游戏安装目录或工具目录里测试")
    if world:
        world=clean(world)
        check(world not in game.parents and runtime.world_version(world)==meta['data_version'],"测试目录或世界 DataVersion 不匹配")
        runtime.check_tree(world)
        check(not (world/'datapacks').exists() or not any((world/'datapacks').iterdir()),"无 Mod 通道只接受不带额外数据包的已关闭副本")
    elif not menu:check(meta['flat'],"此版本请指定 --menu，只做观察请用 attach")
    game.mkdir(parents=True)
    for k in ("screenshots","temp","temp/natives","home","logs"): (game/k).mkdir()
    if jars:
        (game/"mods").mkdir()
        for src,item in zip(jars,records):
            dest=game/"mods"/src.name
            shutil.copyfile(src,dest)
            check(runtime.sha(dest)==item["sha256"],"待测文件发生变化")
    for p in packs:
        dest=game/"config/flymetothemcoo/packs"/p.name
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(p,dest)
        digest=runtime.sha(dest)
        check(digest==runtime.sha(p),"载具包已变化")
        meta["packs"].append({"file":p.name,"sha256":digest})
    if world:runtime.copy_world(world,game/'saves/Lab',meta['data_version'])
    elif not menu:flat_world(game/'saves/Lab',meta)
    w,h=size
    options=[f"version:{meta['data_version']}","fullscreen:false",
             "skipMultiplayerWarning:true","lang:zh_cn","pauseOnLostFocus:true",'graphicsPreset:"custom"',"renderDistance:5","simulationDistance:5",
             f"maxFps:{fps}","enableVsync:false","guiScale:2",f"overrideWidth:{w}",f"overrideHeight:{h}"]
    if background:options[options.index("pauseOnLostFocus:true")]="pauseOnLostFocus:false"
    if trace:options.append("chatVisibility:2")
    import quiet
    quiet.write(game,options)
    (game/'offline.hosts').write_text("127.0.0.1 localhost\n",encoding='ascii')
    meta.update(quiet=True,size=list(size),fps=fps,game=str(game),options_hash=runtime.sha(game/"options.txt"))
    return meta


def start(meta):
    check(meta.get("phase")=="READY" and meta.get("mode") in ("plain","private"),"请选择已准备的本局实例")
    private=meta["mode"]=="private"
    background=bool(meta.get("background"))
    check(not background or (not private and meta.get("cursor_guard")),"常驻局需要独立的窗口保护")
    if private:
        check(meta.get("desktop") and meta.get("cursor_guard"),"后台测试要求独立桌面和鼠标保护")
        import plain_smoke
        plain_smoke.assert_desktop(meta["desktop"])
    game=clean(meta["game"])
    if meta.get("probe") or "cotick_local" in meta["loaded_mods"]:
        import preference
        preference.require_full()
        check(meta.get("probe") and "cotick_local" in meta["loaded_mods"],"探针配置不完整")
    current,cp=layout(meta["source"],meta["java"],True,bool(meta["loaded_mods"]))
    check(all(meta[k]==current[k] for k in current),"准备后运行环境发生变化，请重新准备")
    check(not (game/'client.log').exists() and runtime.sha(game/"options.txt")==meta["options_hash"],"实例已启动或选项已变更")
    for directory,items in ((game/"mods",meta["inputs"]),(game/"config/flymetothemcoo/packs",meta["packs"])):
        check(not directory.exists() if not items else
              {p.name:runtime.sha(clean(p)) for p in directory.iterdir()}=={r["file"]:r["sha256"] for r in items},"额外文件或依赖发生变化")
    if private or background:
        import window_guard
        cp,meta["mouse_binding"]=window_guard.protected_binding(
            game,cp,[game/"mods"/r["file"] for r in meta["inputs"]],current["java"] if background else None)
    import quiet
    env=quiet.environment(game)
    w,h=meta['size']
    cmd=[str(Path(current["java"])/"bin/java.exe"),"-Xms384m","-Xmx2560m","-XX:ActiveProcessorCount=4",
         "-Dstdout.encoding=UTF-8","-Dstderr.encoding=UTF-8","-Djava.awt.headless=true","-Djava.net.useSystemProxies=false",
         f"-Djdk.net.hosts.file={game/'offline.hosts'}",f"-Duser.home={game/'home'}",f"-Djava.io.tmpdir={game/'temp'}",
         f"-Dorg.lwjgl.system.SharedLibraryExtractPath={game/'temp/natives'}","--enable-native-access=ALL-UNNAMED",
         "-cp",cp,current["main"],"--username","CoTick","--uuid","bc02d148-450f-474e-a044-29cb1d333b37","--accessToken","0",
         "--version",meta['minecraft'],"--gameDir",str(game),"--assetsDir",current["assets"],"--assetIndex",current["asset_index"],
         "--width",str(w),"--height",str(h),"--disableMultiplayer","--disableChat"]
    if background:cmd.insert(1,"-Dcotick.window="+meta["session"])
    if meta.get("probe"):cmd.insert(1,"-Dcotick.local="+meta["session"])
    if meta["flyme_dev"]:cmd.insert(1,"-Dflymetothemcoo.devHooks=true")
    if meta['scene']!='menu':cmd+=["--quickPlaySingleplayer","Lab"]
    check(len(subprocess.list2cmdline(cmd))<32760,"Java 类路径过长")
    with (game/"client.log").open("xb") as log:
        if private:
            proc=plain_smoke.PrivateChild(meta["desktop"],cmd,game,env,log)
        else:
            proc=subprocess.Popen(cmd,cwd=game,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
    meta.update(pid=proc.pid,created=winlocal.process_stamp(proc.pid))
    check(meta['created'] and proc.poll() is None,"测试端启动失败，请检查 client.log")
    return proc


def handles(pid,include_hidden=False):
    result=[]
    @c.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    def visit(hwnd,_):
        owner=wt.DWORD()
        winlocal.ui.GetWindowThreadProcessId(hwnd,c.byref(owner))
        if owner.value==pid:
            cls=c.create_unicode_buffer(80)
            winlocal.ui.GetClassNameW(hwnd,cls,len(cls))
            if cls.value=="GLFW30" and (include_hidden or winlocal.window(pid,hwnd)['visible']):result.append(hwnd)
        return True
    winlocal.ui.EnumWindows(visit,0)
    return result
