"""Local javac only. No network, Gradle daemon, annotation processors, or editing existing source."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from runtime import check, clean, sha, jsonfile, inspect_mod
from plain_session import put


def fingerprint(paths, recipe):
    h = hashlib.sha256(json.dumps(recipe,sort_keys=True,separators=(",",":")).encode())
    for name,p in sorted(paths.items()):
        h.update(name.encode()+b"\0"+bytes.fromhex(sha(clean(p))))
    return h.hexdigest()


def files(root):
    paths = {}
    for directory,suffix in (("src",".java"),("resources",".json")):
        folder = clean(root/directory)
        check(folder.is_dir(),f"缺少 {directory}")
        for p in sorted(folder.rglob("*")):
            clean(p)
            if p.is_dir():
                continue
            check(p.is_file() and p.suffix==suffix and p.stat().st_size<1024**2,
                  f"仅接受 .java 源码和 .json 资源，检查 {p.name}")
            paths[p.relative_to(root).as_posix()] = p
    check(1<=len(paths)<=128 and "resources/fabric.mod.json" in paths,"本地探针项目结构异常")
    return paths


def compile_local(root, jdk, major, cp, recipe, *, retry=False, legacy=False):
    from preference import require_full
    require_full()
    root = clean(root)
    paths = files(root)
    jdk = Path(jdk)
    compiler = jdk/"bin/javac.exe"
    check(compiler.is_file(),f"需要完整 JDK {major}")
    sources = [p for n,p in paths.items() if n.startswith("src/")]
    check(sources,"没有可编译的 Java 源文件")
    pinned = {**paths,"jdk/release":jdk/"release","jdk/javac":compiler}
    key = fingerprint(pinned,{"release":major,"recipe":recipe,"build":1})
    cache = clean(root/"build"/key)
    cache.mkdir(exist_ok=True,parents=True)
    out = clean(cache/("CoTick-3.0.0+26.2.jar" if legacy else "CoTick-local.jar"))
    receipt, failure = clean(cache/"build.json"),clean(cache/"failure.json")
    if receipt.is_file() and out.is_file():
        last = jsonfile(receipt)
        check(last["key"]==key and sha(out)==last["sha256"],"构建缓存被修改，保留现场，请核对后改用新工程")
        return {**last,"jar":str(out),"cached":True}
    check(not out.exists() and not receipt.exists(),"构建缓存不完整，先检查同一项目有无其他编译任务")
    if failure.is_file() and not retry:
        raise ValueError("相同输入已失败，未重复编译。请修正后再试，或显式 --retry。"+jsonfile(failure)["error"][:420])
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "WINDIR","SYSTEMROOT","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","TEMP","TMP","PROCESSOR_ARCHITECTURE"}}
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        classes = Path(tmp)/"classes"
        classes.mkdir()
        args = [compiler,"-J-Dfile.encoding=UTF-8","-J-Duser.language=en","--release",str(major),"-proc:none",
                "-encoding","UTF-8","-cp",cp,"-d",classes,*sources]
        check(len(subprocess.list2cmdline(list(map(str,args))))<32760,"javac 命令太长，缩短实验路径")
        try:
            result = subprocess.run(args,cwd=root,env=env,capture_output=True,stdin=subprocess.DEVNULL,timeout=90,
                                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except subprocess.TimeoutExpired:
            put(failure,{"key":key,"error":"javac 超时"})
            raise ValueError("javac 超时，本次未输出 JAR") from None
        if result.returncode:
            reason = (result.stderr or result.stdout).decode("utf8","replace").strip()[:2400] or "javac failed"
            put(failure,{"key":key,"error":reason})
            raise ValueError(reason[:700])
        check(fingerprint(pinned,{"release":major,"recipe":recipe,"build":1})==key and files(root)==paths,
              "编译过程中源文件发生了变化，未使用该产物")
        jar = Path(tmp)/"out.jar"
        with zipfile.ZipFile(jar,"x") as z:
            for folder in (root/"resources",classes):
                for item in sorted(folder.rglob("*")):
                    if item.is_file():
                        z.writestr(zipfile.ZipInfo(item.relative_to(folder).as_posix()),clean(item).read_bytes(),
                                   compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
        meta = inspect_mod(jar)
        check(meta["id"]==("cotick" if legacy else "cotick_local"),"本地探针 ID 不符")
        check(not out.exists(),"同一构建正在进行，请稍后复用")
        jar.rename(out)
        record = {"key":key,"sha256":meta["sha256"],"id":meta["id"],"java":major}
        put(receipt,record)
        failure.unlink(missing_ok=True)
        return {**record,"jar":str(out),"cached":False}
