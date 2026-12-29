"""Offline MC 26.2 launcher & bridge builder. Never edits the donor instance."""
from __future__ import annotations
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = "同刻 CoTick"
MOD_ID = "cotick"
LEGACY_MOD_ID = "mc_agent_bridge"
PROBE_IDS = frozenset((MOD_ID, LEGACY_MOD_ID, "cotick_local"))
MARKER = ".cotick"
LEGACY_MARKER = ".mc-agent-lab"
VERSION = "26.2"
DATA_VERSION = 4903


def check(valid, message):
    if not valid:
        raise ValueError(str(message))


def jsonfile(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def clean(path):
    path = Path(os.path.abspath(path))
    check(path.resolve() == path, f"路径含重定向或链接，换用真实路径 {path}")
    return path


def check_tree(source):
    clean(source)
    for parent, dirs, files in os.walk(source, onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs + files:
            p = Path(parent) / name
            check(not (getattr(p.lstat(), "st_file_attributes", 0) & 1024) and not p.is_symlink(),
                  f"存档包含链接或重解析点 {p}")


def tree_hash(source):
    """Fingerprint the actual, locked copy, not a list read from a running world."""
    digest=hashlib.sha256()
    for p in sorted(source.rglob("*")):
        if p.is_file() and p.name!="session.lock" and "voxy" not in p.relative_to(source).parts:
            digest.update(p.relative_to(source).as_posix().encode("utf-8")+b"\0"+bytes.fromhex(sha(p)))
    return digest.hexdigest()


def world_version(source):
    try:
        import nbtlib
    except ImportError:
        raise ValueError("复制存档需要 nbtlib，空白实验无需此依赖") from None
    level = nbtlib.load(source / "level.dat")["Data"]
    return int(level["DataVersion"])


def copy_world(source, dest, expected_version=DATA_VERSION):
    """Windows: hold the entire existing lock byte while copying. Never create a source lock."""
    import msvcrt
    check_tree(source)
    check(source not in dest.parents, "目标目录不能在源世界下")
    lock = source / "session.lock"
    handle = None
    try:
        if lock.exists():
            handle = lock.open("rb")
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBRLCK, 1)
            except OSError:
                raise ValueError("源世界可能正在运行，停止复制") from None
        before = (source / "level.dat").stat().st_mtime_ns
        check(world_version(source) == expected_version, "源世界版本已变化")
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns("session.lock", "voxy"))
        check((source / "level.dat").stat().st_mtime_ns == before
              and (handle is not None or not lock.exists()), "复制期间源世界发生变化，拒绝启动")
    finally:
        if handle is not None:
            handle.close()


def select_jdk(explicit=None):
    candidates = [explicit] if explicit else [os.environ.get("COTICK_JDK") or os.environ.get("MC_LAB_JDK"), os.environ.get("JAVA_HOME"),
        Path(shutil.which("java")).parent.parent if shutil.which("java") else None,
        *Path("D:/MC/jdk25").glob("jdk-25*"),
        Path(os.environ.get("APPDATA", "")) / ".minecraft/runtime/java-runtime-epsilon"]
    for folder in filter(None, candidates):
        jdk = Path(folder).resolve()
        if ((jdk/"bin/java.exe").is_file() and (jdk/"release").is_file() and
                re.search(r'(?m)^JAVA_VERSION="25(?:\.|")', (jdk/"release").read_text(encoding="utf-8"))):
            return jdk
    raise ValueError("未找到 Java 25，请指定 --jdk <JDK25根目录>")


def local_lib(root, spec):
    artifact = spec.get("downloads", {}).get("artifact", {})
    parts = spec["name"].split(":")
    group, mod, version = parts[:3]
    filename = "-".join(parts[1:]) + ".jar"
    rel = artifact.get("path") or "/".join([group.replace(".", "/"), mod, version, filename])
    path = (root / rel).resolve()
    check(root in path.parents and path.suffix.lower()==".jar", f"无效的库路径 {rel}")
    return path


def allowed(spec):
    if "natives-" in spec["name"] and not spec["name"].endswith(":natives-windows"):
        return False
    rules = spec.get("rules")
    if not rules:
        return True
    permit = False
    for rule in rules:
        system = rule.get("os", {})
        if (system.get("name","windows") == "windows"
            and system.get("arch","amd64") in ("x86_64", "amd64") and not rule.get("features")
            and re.match(system.get("version", ".*"), platform.version())):
            permit = rule["action"] == "allow"
    return permit


def discover():
    """Known, local layouts only. Never walk disks or pick among unrelated instances."""
    for project in (Path.cwd(), *Path.cwd().parents):
        lab=project/".sandbox"
        if (lab/"lib/minecraft-26.2.jar").is_file() and (lab/"assets/indexes/32.json").is_file():
            return lab, None
    roots = [Path(os.environ.get("APPDATA","."))/".minecraft", Path.home()/"MC/.minecraft"]
    for drive in ("D:/","E:/"):
        roots.extend([Path(drive)/"MC/.minecraft",Path(drive)/Path.home().name/"MC/.minecraft"])
    found=[]
    for folder in roots:
        for p in (folder/"versions").glob("26.2*"):
            if not (p/(p.name+".jar")).is_file() or not (p/(p.name+".json")).is_file():
                continue
            try:
                profile=jsonfile(p/(p.name+".json"))
                if profile.get("mainClass")=="net.fabricmc.loader.impl.launch.knot.KnotClient" and not profile.get("inheritsFrom"):
                    found.append(p)
            except (OSError,ValueError):
                continue
    found=list(dict.fromkeys(found))
    if len(found)>1:
        raise ValueError("发现多份 Fabric 环境，按任务选择 --instance " + " | ".join(map(str,found)))
    return None, (found[0] if found else None)


def layout(args):
    check(os.name == "nt" and platform.machine().upper() in ("AMD64","X86_64"), "此客户端仅支持 Windows x64")
    jdk = select_jdk(args.jdk)
    instance = args.instance
    sandbox = args.sandbox
    if not instance and not sandbox:
        for prefix in ("COTICK_", "MC_LAB_"):
            sandbox = os.environ.get(prefix+"SANDBOX")
            instance = None if sandbox else os.environ.get(prefix+"INSTANCE")
            if instance or sandbox:
                break
        if not instance and not sandbox:
            sandbox,instance=discover()
    check(instance or sandbox, "指定 --sandbox <含 lib 和 assets 的目录> 或 --instance <完整 Fabric 26.2 版本目录>")
    if sandbox:
        source = Path(sandbox).resolve()
        assets = source / "assets"
        libs = sorted((source / "lib").glob("*.jar"))
        games = [p for p in libs if p.name == "minecraft-26.2.jar"]
        check(len(games)==1, f"缺少 {source / 'lib/minecraft-26.2.jar'}")
        game = games[0]
        check(not [p for p in libs if p.name.startswith("minecraft-") and p != game], "lib 混入多个游戏版本")
    else:
        source = Path(instance).resolve()
        root = source.parent.parent
        assets = root / "assets"
        profile = jsonfile(source / (source.name+".json"))
        check(profile.get("mainClass") == "net.fabricmc.loader.impl.launch.knot.KnotClient"
              and not profile.get("inheritsFrom"), "需要合并完成的 Fabric 配置，未展开的继承配置请改用 --sandbox")
        check(str(profile.get("assets", profile.get("assetIndex",{}).get("id"))) == "32", "资源索引与 26.2 不符")
        libs = [local_lib((root/"libraries").resolve(), item) for item in profile["libraries"] if allowed(item)]
        game = source / (source.name+".jar")
        libs.append(game)
    missing = [str(p) for p in [game, assets/"indexes/32.json", *libs] if not p.is_file()]
    check(not missing, f"本机缺 {len(missing)} 个文件，前五个 {missing[:5]}")
    with zipfile.ZipFile(game) as z:
        version = json.loads(z.read("version.json"))
    check(version.get("id") == VERSION and version.get("world_version")==DATA_VERSION, f"MC 版本不符 {version.get('id')}")
    loader = [p for p in libs if p.name.startswith("fabric-loader-")]
    check(len(loader)==1, "需要唯一 Fabric Loader")
    loader_version = re.match(r"fabric-loader-(\d+)\.(\d+)\.(\d+)",loader[0].name)
    check(loader_version and tuple(map(int,loader_version.groups())) >= (0,19,3), "此构建需要 Fabric Loader 0.19.3 或以上")
    check(all(";" not in str(p) for p in libs), "JAR 路径不能含分号")
    info = {"java": str(jdk), "source": str(source), "minecraft": VERSION, "dataVersion": DATA_VERSION,
            "loader": loader[0].name, "libraries": len(libs), "assets": str(assets), "game_sha256": sha(game)}
    info["source_kind"]="sandbox" if sandbox else "instance"
    if hasattr(args,"mod"):
        info["lib_sha256"]=hashlib.sha256("".join(sha(p) for p in libs).encode("ascii")).hexdigest()
    return info, os.pathsep.join(str(p) for p in libs)


def inspect_mod(jar):
    check(jar.is_file() and jar.suffix.lower()==".jar", f"不是模组 JAR {jar}")
    with zipfile.ZipFile(jar) as z:
        meta = json.loads(z.read("fabric.mod.json"))
    return {"id":meta["id"], "version":meta["version"], "file":jar.name, "sha256":sha(jar)}


def validate_mods(args,info,cp,dry):
    jars = [p.resolve() for p in args.mod]
    records = [inspect_mod(p) for p in jars]
    ids = {m["id"] for m in records}
    check(not ids.intersection(PROBE_IDS|{"aero_lab","aero_lab_pad"}),"不能额外加载调试探针")
    if not dry:
        from probe_compat import build as compatibility
        result = compatibility(info,cp)
        path = Path(result["jar"])
        bridge = inspect_mod(path)
        check(bridge["id"]==MOD_ID and bridge["version"]=="3.0.0+26.2" and
              bridge["sha256"]==result["sha256"],"兼容探针版本或校验不符")
        jars.insert(0,path)
        records.insert(0,bridge)
    check(len(records)==len({m["id"] for m in records})==len({p.name.lower() for p in jars}),"重复 Mod ID 或 JAR 文件名")
    return jars,records


def build(args):
    from probe_compat import build as compatibility
    info,cp = layout(args)
    out = clean(args.out)
    check(out.suffix.lower()==".jar" and not out.exists() and not out.is_relative_to(ROOT),
          "请在 Skill 目录外指定未使用的 .jar 路径")
    install = Path(info["source"])
    if info["source_kind"]=="instance":
        install = install.parent.parent
    check(not out.is_relative_to(install),"不写入游戏安装目录")
    result = compatibility(info,cp)
    out.parent.mkdir(parents=True,exist_ok=True)
    with Path(result["jar"]).open("rb") as src,out.open("xb") as dest:
        shutil.copyfileobj(src,dest)
    check(sha(out)==result["sha256"],"复制构建产物时发生变化")
    return {**inspect_mod(out),"cached":result["cached"]}


def check_launch(args):
    check(getattr(args,"take",False) or getattr(args,"isolated_guest",False),
          "工作机默认禁止后台启动 MC。等用户明确接手后用 --take，后台实验仅限单独的虚拟机或专用测试机")


def prepare(args, dry=False):
    if not dry:
        check_launch(args)
    info, cp = layout(args)
    jars, mods = validate_mods(args,info,cp,dry)
    info["mods"] = mods
    info["flyme_dev"] = bool(args.flyme_dev)
    info["hotkeys"] = not args.no_hotkeys
    info.update(product=PRODUCT,tool_id=MOD_ID,scripts_version="4.0.0",on_return=args.on_return,hud=not args.no_hud,
                captures=not args.no_captures,gamepad=args.gamepad,monitor=True,gap_ms=args.gap_ms,
                replay_binds=args.replay_bind,java_version=Path(info["java"]).name,
                host={"os":platform.system(),"release":platform.release(),"arch":platform.machine(),"logical_cpu":os.cpu_count()})
    check(100<=args.gap_ms<=60000,"异常检测阈值范围 100–60000 毫秒")
    check(args.gamepad is None or 0<=args.gamepad<=15,"手柄槽位 0–15")
    check(len(args.replay_bind)<=64 and all(re.fullmatch(r"key\.[a-z0-9_.-]+\.[a-zA-Z0-9_.-]+",n) for n in args.replay_bind),
          "仅放行明确指定的模组游戏按键名")
    check(len(set(p.name.lower() for p in args.config))==len(args.config) and
        all(p.is_file() and p.suffix.lower() in (".toml",".json",".json5",".properties",".cfg",".conf",".yaml",".yml")
            and p.stat().st_size<=2097152 for p in args.config),"使用文件名唯一的本地配置，每份不超过 2 MiB")
    info["config_inputs"]=[{"file":p.name,"sha256":sha(p)} for p in args.config]
    check(not args.flyme_dev or any(m["id"]=="flymetothemcoo" for m in mods), "--flyme-dev 需要 --mod 指定 FlyMe")
    world = clean(args.world) if args.world else None
    if world:
        check(world_version(world)==DATA_VERSION, f"存档 DataVersion {world_version(world)} 与 4903 冲突")
    check(all(p.is_file() and p.suffix.lower()==".zip" and zipfile.is_zipfile(p) for p in args.pack),
          "载具包需要可读取的 ZIP")
    check(len({p.name.lower() for p in args.pack}) == len(args.pack), "重名载具包")
    check(60 <= args.idle <= 86400, "后台空闲退出秒数限 60–86400")
    check(640 <= args.size[0] <= 3840 and 360 <= args.size[1] <= 2160, "尺寸超出 640×360 到 3840×2160")
    check(20 <= args.fps <= 240, "帧率范围 20–240")
    info["scene"] = "copy" if world else "menu" if args.menu else "flat"
    if info["scene"]=="flat": info["world_seed"]=26849
    if dry:
        return info
    game = clean(args.run)
    check(not game.exists(), f"每局指定一个全新目录，已有 {game}")
    check(not world or world not in (game,*game.parents), "测试目录不能位于源存档中")
    for p in (Path(info["source"]), Path(info["assets"]), ROOT):
        check(p not in (game,*game.parents), f"另选隔离目录，不在 {p} 内启动")
    game.mkdir(parents=True)
    for name in ("mods", "bridge/ack", "bridge/tapes", "bridge/baseline", "screenshots", "temp", "home", "config"):
        (game/name).mkdir(parents=True)
    if world:
        copy_world(world, game/"saves/Lab")
        info["world_hash"]=tree_hash(game/"saves/Lab")
        if getattr(args,"expected_world",None):
            check(info["world_hash"]==args.expected_world,"指定的初始世界已变化，不启动对照组")
    for p,rec in zip(args.config,info["config_inputs"]):
        baseline=game/"bridge/baseline"/p.name
        shutil.copyfile(p,baseline)
        check(sha(baseline)==rec["sha256"],"配置在复制时发生变化")
        shutil.copyfile(baseline,game/"config"/p.name)
    for path, meta in zip(jars, mods):
        copy = game/"mods"/path.name
        shutil.copyfile(path, copy)
        check(sha(copy)==meta["sha256"], f"模组在复制时发生变化 {path.name}")
    info["packs"] = []
    for p in args.pack:
        copy = game/"config/flymetothemcoo/packs"/p.name
        copy.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,copy)
        check(sha(copy)==sha(p),"载具包在复制时发生变化")
        info["packs"].append({"file":copy.name,"sha256":sha(copy)})
    token = secrets.token_hex(16)
    (game/MARKER).write_text(token+"\n", encoding="ascii")
    (game/"offline.hosts").write_text("127.0.0.1 localhost\n", encoding="ascii")
    w, h = args.size
    (game/"options.txt").write_text(f"""version:4903
fullscreen:false
onboardAccessibility:false
tutorialStep:none
skipMultiplayerWarning:true
lang:zh_cn
pauseOnLostFocus:false
renderDistance:5
simulationDistance:5
maxFps:{args.fps}
enableVsync:false
soundCategory_master:0.0
guiScale:2
overrideWidth:{w}
overrideHeight:{h}
""", encoding="utf-8")
    info["options_sha256"]=sha(game/"options.txt")
    if getattr(args,"expected_inputs",None):
        for k,v in args.expected_inputs.items():
            actual = [item for item in mods if item["id"] not in PROBE_IDS] if k=="mods" else info.get(k)
            check(actual==v,f"重建时环境有变动 {k}，未启动")
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "WINDIR","SYSTEMROOT","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS"}}
    env.update(ALSOFT_DRIVERS="null", TEMP=str(game/"temp"), TMP=str(game/"temp"),
               APPDATA=str(game/"home"), LOCALAPPDATA=str(game/"home"), USERPROFILE=str(game/"home"))
    cmd = [str(Path(info["java"])/"bin/java.exe"), "-Xms384m","-Xmx3072m","-XX:ActiveProcessorCount=4",
           "-Dstdout.encoding=UTF-8","-Dstderr.encoding=UTF-8","-Djava.awt.headless=true",
           "-Djava.net.useSystemProxies=false",f"-Djdk.net.hosts.file={game / 'offline.hosts'}",
           f"-Duser.home={game/'home'}",f"-Djava.io.tmpdir={game/'temp'}",
           f"-Dorg.lwjgl.system.SharedLibraryExtractPath={game/'temp/natives'}","--enable-native-access=ALL-UNNAMED",
           f"-Dcotick.session={token}", f"-Dcotick.scene={info['scene']}", f"-Dcotick.idle={args.idle}",
           "-cp",cp,"net.fabricmc.loader.impl.launch.knot.KnotClient","--username","CoTick",
           "--uuid","bc02d148-450f-474e-a044-29cb1d333b37","--accessToken","0",
           "--version",VERSION,"--gameDir",str(game),"--assetsDir",info["assets"],"--assetIndex","32",
           "--width",str(w),"--height",str(h),"--disableMultiplayer","--disableChat"]
    if args.flyme_dev:
        cmd.insert(1, "-Dflymetothemcoo.devHooks=true")
    if args.no_hotkeys:
        cmd.insert(1, "-Dcotick.noHotkeys=true")
    if args.no_hud: cmd.insert(1,"-Dcotick.noHud=true")
    if args.no_captures: cmd.insert(1,"-Dcotick.noCaptures=true")
    if args.on_return=="continue": cmd.insert(1,"-Dcotick.continue=true")
    if args.gamepad is not None: cmd.insert(1,f"-Dcotick.pad={args.gamepad}")
    if args.replay_bind: cmd.insert(1,"-Dcotick.replayBinds="+",".join(args.replay_bind))
    if getattr(args,"retest",False):
        cmd.insert(1,"-Dcotick.retest=true")
        info["retest"]=True
    check(len(subprocess.list2cmdline(cmd)) < 32760, "类路径过长，请使用短路径的 --sandbox")
    from winlocal import process_stamp
    with (game/"client.log").open("xb") as log:
        priority=0 if getattr(args,"take",False) else subprocess.BELOW_NORMAL_PRIORITY_CLASS
        proc = subprocess.Popen(cmd, cwd=game, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW | priority)
    info.update(session=token, pid=proc.pid, created=process_stamp(proc.pid), run=str(game),
                started_ms=int(time.time()*1000), idle=args.idle, size=args.size, fps=args.fps)
    save(game/"session.json",info)
    check(info["created"] and proc.poll() is None, f"启动失败，检查 {game/'client.log'}")
    from observer import launch
    from control import Session
    try:
        info["monitor_ready"]=bool(launch(Session(game)).get("online"))
    except OSError as error:
        info["monitor_ready"]=False
        info["monitor_error"]=str(error)
    return info
