"""Optional, pinned source-only migration for the 26.2 bridge. Never part of a normal update."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile

import preference
import probe_build
from runtime import check, clean, sha, ROOT
from update import fetch, digest

COMMIT = "b04bfe08a617b1d8fa20129410d6e487083944e7"
PINNED = {
    "resources/cotick.mixins.json": "52410dac92240d09e8a13b0b5c7f5438a3418e8a29fdd482a1d9e11263b2ad7a",
    "resources/fabric.mod.json": "e4a2f40d7a1aa9003bc91ef95ed7c8181e8ada69fd9c4ae92c66762718016eca",
    "src/dev/cotick/Activate.java": "c41c1b8ba08786dd4aa0fe70474247b47f03a3356c5da2e5fa4263ebf4925cc1",
    "src/dev/cotick/Bridge.java": "b0d1bee4b65453ebbd0465d2c6fae247fff0827297c0ee33c4a256a04b10c78a",
    "src/dev/cotick/FocusGuard.java": "2d241aca6ffb3c87c96ca6e5702b71b873c9e925be7c1f81caf8ee414e2d5e07",
    "src/dev/cotick/Inputs.java": "38a4299040ba6472d8058b4d2678a632426915fff74cbeb8fe990fe620179869",
    "src/dev/cotick/Journal.java": "866efdcb49466503c226719ec2992d6a2fd810b33cc195e4f766253e559118cc",
    "src/dev/cotick/mixin/ClickAccess.java": "daa3c154da84857d0c3cdd210d50c652dc708b3704f1347596d30da993e84676",
    "src/dev/cotick/mixin/ClientHook.java": "a30b4182d78e66b7fcfda172fde0cdfd8cbf1822423b67790b82bb1ce8b0cb64",
    "src/dev/cotick/mixin/CursorHook.java": "7c6a611de80845ca6750f152807d1da7aa9bea71f2fb42a5895e8149f00ccadc",
    "src/dev/cotick/mixin/FocusHook.java": "e70b2c8a0b676cf85720e88084e31f0aa8a67499980e4369c5714efdc2d66f92",
    "src/dev/cotick/mixin/HudHook.java": "a1cda7ccb63a26d9e26fad36e3f0d20a9bc24ab857d5dc7c1a29b7f3296b264a",
    "src/dev/cotick/mixin/KeysHook.java": "1f7325fda9e654fa8c8518369d95871318a7845a4e8b17739b0603477599005b",
    "src/dev/cotick/mixin/MouseHook.java": "6ef28f643276768a56c2a4ce7df7e412ba1e83a3a248185f539334d080185642",
    "src/dev/cotick/mixin/PauseHook.java": "ce1d6a799ad7909705d022233ec224196a16a54ad6e84c4b7f04de6719e43806",
    "src/dev/cotick/mixin/ServerHook.java": "c3b3c92ab588d9237732e5ee444915d2d27bfbfcc0034d9a813a32eb6ed0190b",
    "src/dev/cotick/Panel.java": "bc0946ce21d0c60fb77aac27eab9d062a21521d1c6fb8e61eb212a4942aa5706",
    "src/dev/cotick/Replay.java": "374d471e1ab586b737dffeac4b259f4da8bb5a113d1fd685b1e8564f4fbbd381",
    "src/dev/cotick/Telemetry.java": "7674ed92fef58c91fa033b5001770b719ae83743bfaee70a5d3c877e165a9158"
}


def folder():
    p = clean(preference.home()/"compat"/COMMIT)
    check(not p.is_relative_to(ROOT),"兼容缓存应在 Skill 外")
    return p


def verify(root):
    paths = probe_build.files(root)
    check(set(paths)==set(PINNED) and all(sha(paths[n])==v for n,v in PINNED.items()),
          "兼容源码与固定版本不一致，未覆盖本地修改")


def obtain(source=None):
    preference.require_full()
    dest = folder()
    cached = dest.exists()
    if not cached:
        check(source is not None or os.getenv("COTICK_NO_UPDATE")!="1","离线模式请指定本地 3.1.1 的 bridge 路径")
        def get(n):
            if source is None:
                data = fetch(f"https://raw.githubusercontent.com/RSEGordon/cotick/{COMMIT}/bridge/{n}",262144,18)
            else:
                data = clean(Path(source)/n).read_bytes()
            check(digest(data)==PINNED[n],f"旧版兼容源码校验失败 {n}")
            return n,data
        with ThreadPoolExecutor(max_workers=4) as pool:
            parts = list(pool.map(get,PINNED))
        dest.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp)/"bridge"
            for n,data in parts:
                path = stage/n
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(data)
            verify(stage)
            stage.rename(dest)
    verify(dest)
    return {"legacy":"26.2","sourceFiles":len(PINNED),"cached":cached,"compiled":False}


def build(info,cp):
    preference.require_full()
    root = folder()
    check(root.exists(),"仅 26.2 兼容功能需要旧源码，先用 probe legacy --source <旧 bridge 目录> 或 probe legacy --fetch")
    verify(root)
    libraries = digest("".join(sha(Path(p)) for p in cp.split(os.pathsep)).encode())
    return probe_build.compile_local(root,info["java"],25,cp,{"commit":COMMIT,"libraries":libraries},legacy=True)
