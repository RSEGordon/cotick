"""One local choice outside the install directory. Importing this file never writes or calls home."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile

MODES = ("plain", "full")
QUESTION = "这台电脑以后默认用纯脚本版（不加 CoTick Mod），还是完整版（先用脚本，缺少信号时在本机编译探针）？选择只保存在本机，随时可改。"


def home():
    custom = os.getenv("COTICK_HOME")
    if custom:
        return Path(custom).expanduser().resolve()
    parent = os.getenv("LOCALAPPDATA")
    return (Path(parent) / "CoTick" if parent else Path.home() / ".cotick").resolve()


def path():
    return home() / "preferences.json"


def current():
    try:
        p = path()
        if p.is_symlink() or p.stat().st_size > 4096:
            return None
        data = json.loads(p.read_bytes())
        if isinstance(data, dict) and data.get("schema") == 1 and data.get("mode") in MODES:
            return data["mode"]
    except (OSError, ValueError):
        pass
    return None


def save(mode):
    if mode not in MODES:
        raise ValueError("invalid-mode")
    p = path()
    root = Path(__file__).resolve().parents[1]
    if p.is_relative_to(root) or p.is_symlink():
        raise ValueError("unsafe-preference-path")
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write((json.dumps({"schema":1, "mode":mode}) + "\n").encode())
    try:
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def reset():
    p = path()
    if p.is_symlink() or p.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("unsafe-preference-path")
    p.unlink(missing_ok=True)


def require_full():
    mode = current()
    if mode != "full":
        raise ValueError(QUESTION if not mode else "已选纯脚本版。仅在用户明确切换后运行 update.py --choose full。")
    if not Path(__file__).with_name("probe.py").is_file():
        raise ValueError("已选完整版，本地还缺构建脚本。联网运行 update.py，当前可以先用 plain。")
