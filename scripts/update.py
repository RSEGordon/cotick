"""Once per new task. Check a tiny public index, keep working offline on failure."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
INDEX = "skill-manifest.json"
ORIGIN = "https://github.com/RSEGordon/cotick"
REMOTE = "https://raw.githubusercontent.com/RSEGordon/cotick/main/" + INDEX
ARCHIVE = "https://codeload.github.com/RSEGordon/cotick/zip/refs/heads/main"
CORE = {"SKILL.md", "agents/openai.yaml", "scripts/cotick.py", "scripts/update.py",
        "scripts/runtime.py", "bridge/resources/fabric.mod.json"}
PLAIN_CORE=(CORE-{"bridge/resources/fabric.mod.json"})|{"scripts/plain.py","scripts/plain_launch.py",
    "scripts/plain_session.py","scripts/plain_monitor.py","scripts/plain_trace.py","scripts/plain_profile.py",
    "scripts/plain_smoke.py","scripts/plain_replay.py","assets/plain.html","references/plain.md"}


def script_file(name):
    return not name.lower().startswith("bridge/") and not name.lower().endswith((".jar",".java",".class"))


def script_edition(m):
    return {**m,"edition":"plain","files":{n:v for n,v in m["files"].items() if script_file(n)}}


def encode(m):
    return (json.dumps(m,ensure_ascii=False,indent=2)+"\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url, limit, seconds):
    # Limit total wall time, including DNS. A slow request never writes to disk.
    result = []
    def read():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CoTick-updater", "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=seconds) as response:
                if response.url != url:
                    return
                data = response.read(limit + 1)
                if len(data) <= limit:
                    result.append(data)
        except Exception:
            pass
    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    thread.join(seconds)
    if not result:
        raise OSError("remote-unavailable")
    return result[0]


def parse(raw):
    m = json.loads(raw)
    files = m["files"]
    edition=m.get("edition","full")
    core=PLAIN_CORE if edition=="plain" else CORE
    if (m["schema"] != 1 or type(m["revision"]) is not int or m["revision"] < 1 or
        not re.fullmatch(r"\d+\.\d+\.\d+", m["version"]) or not isinstance(files, dict)
        or edition not in ("plain","full") or not core <= files.keys() or len(files) > 256
        or (edition=="plain" and not all(script_file(n) for n in files))):
        raise ValueError("invalid-manifest")
    for name, sha in files.items():
        if (name != "SKILL.md" and not re.fullmatch(
                r"(?:agents|assets|bridge|references|scripts)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_+.-]+\.(?:py|java|json|yaml|jar|md|html)",name)
                or not re.fullmatch("[0-9a-f]{64}", sha)):
            raise ValueError("invalid-file")
    if len({n.casefold() for n in files}) != len(files):
        raise ValueError("ambiguous-path")
    return m


def clean(base, names):
    for name in names:
        path = base / name
        if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_file()):
            raise ValueError("local-redirect")


def ensure_unmodified(base, old, new):
    """Do this before downloading and again before installation to protect local edits."""
    paths = old["files"].keys() | new["files"].keys()
    clean(base, paths | {INDEX})
    if parse((base/INDEX).read_bytes()) != old:
        raise ValueError("local-changed")
    for n in paths:
        f = base / n
        if (digest(f.read_bytes()) if f.is_file() else None) != old["files"].get(n):
            raise ValueError("local-edits")


def apply(base, old, new, index, data):
    """Check the complete payload before touching any managed file. Keep local extras."""
    if old.get("edition","full")!=new.get("edition","full") or parse(index)!=new:
        raise ValueError("edition-mismatch")
    previous, wanted = old["files"], new["files"]
    paths = previous.keys() | wanted.keys()
    clean(base, paths | {INDEX})
    changed = sorted(n for n in paths if previous.get(n) != wanted.get(n))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        prefix = "cotick-main/"
        remote=parse(z.read(prefix + INDEX))
        if old.get("edition")=="plain":
            remote=script_edition(remote)
        if remote != new:
            raise ValueError("remote-changed")
        total = 0
        payload = {}
        for n, expected in wanted.items():
            total += z.getinfo(prefix + n).file_size
            if total > 16 * 1024 * 1024:
                raise ValueError("oversize")
            content = z.read(prefix + n)
            if digest(content) != expected:
                raise ValueError("checksum-mismatch")
            if n in changed:
                payload[n] = content
    # Names come only from the validated manifest. Never extract the repository into the skill.
    with tempfile.TemporaryDirectory(prefix=".cotick-", dir=base) as d:
        temp = Path(d)
        for i, n in enumerate(changed + [INDEX]):
            if n == INDEX or n in wanted:
                (temp / f"new{i}").write_bytes(index if n == INDEX else payload[n])
        ensure_unmodified(base, old, new)
        done = []
        try:
            for i, n in enumerate(changed + [INDEX]):
                f = base / n
                f.parent.mkdir(parents=True, exist_ok=True)
                backup = temp / f"old{i}"
                if f.exists():
                    os.replace(f, backup)
                done.append((f, backup))
                if n == INDEX or n in wanted:
                    os.replace(temp / f"new{i}", f)
        except BaseException:
            for f, backup in reversed(done):
                if backup.exists():
                    os.replace(backup, f)
                else:
                    f.unlink(missing_ok=True)
            raise


def fast_forward(base, fresh):
    """Only a clean official main checkout may fast-forward. Never reset or stash."""
    def git(*args):
        return subprocess.check_output(["git", "-C", str(base), *args], timeout=18, stderr=subprocess.DEVNULL,
                                     env={**os.environ, "GIT_TERMINAL_PROMPT":"0", "GCM_INTERACTIVE":"Never"}).strip()
    if (git("branch", "--show-current") != b"main" or git("status", "--porcelain") or
        git("remote", "get-url", "origin").decode().removesuffix(".git") not in
        (ORIGIN, "git@github.com:RSEGordon/cotick")):
        raise ValueError("protected-checkout")
    git("fetch", "--no-tags", "--quiet", ORIGIN + ".git", "refs/heads/main")
    commit = git("rev-parse", "FETCH_HEAD").decode("ascii")
    if parse(git("show", commit + ":" + INDEX)) != fresh or git("status", "--porcelain"):
        raise ValueError("checkout-changed")
    git("merge", "--ff-only", "--quiet", commit)
    if parse((base/INDEX).read_bytes()) != fresh:
        raise ValueError("not-updated")


def update(base=ROOT, check_only=False):
    if os.environ.get("COTICK_NO_UPDATE") == "1":
        return {"status":"skipped","reason":"disabled"}
    path = base / INDEX
    clean(base, {INDEX})
    local = parse(path.read_bytes())
    raw = fetch(REMOTE, 65536, 2.5)
    remote = parse(raw)
    if remote["revision"] <= local["revision"]:
        return {"status":"current","version":local["version"],"revision":local["revision"]}
    if local.get("edition")=="plain":
        raw=encode(script_edition(remote))
        remote=parse(raw)
        if (base / ".git").exists():
            raise ValueError("protected-checkout")
    elif remote.get("edition")=="plain":
        raise ValueError("edition-mismatch")
    if not check_only:
        if (base / ".git").exists():
            fast_forward(base, remote)
        else:
            ensure_unmodified(base, local, remote)
            apply(base, local, remote, raw, fetch(ARCHIVE, 24 * 1024 * 1024, 20))
    return {"status":"available" if check_only else "updated","version":remote["version"],"revision":remote["revision"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    try:
        result = update(check_only=args.check_only)
    except Exception as exc:
        reason = str(exc) if type(exc) in (ValueError, OSError) and re.fullmatch(r"[a-z-]+", str(exc)) else type(exc).__name__
        result = {"status":"skipped","reason":reason}
    print(json.dumps(result, ensure_ascii=False))
