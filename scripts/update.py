"""CoTick preference and one-channel update check. No network before a choice."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import urllib.request
from urllib.parse import urlsplit
import zipfile

sys.dont_write_bytecode = True
import preference

ROOT = Path(__file__).resolve().parents[1]
INDEX = "skill-manifest.json"
ORIGIN = "https://github.com/RSEGordon/cotick"
REMOTE = "https://raw.githubusercontent.com/RSEGordon/cotick/main/channels/"
MAX_ZIP = 4 * 1024 * 1024
PLAIN_CORE = {"SKILL.md", "agents/openai.yaml", "scripts/agent.py", "scripts/cotick.py", "scripts/update.py",
              "scripts/preference.py", "scripts/samples.py", "scripts/runtime.py", "scripts/plain.py", "scripts/plain_launch.py",
              "scripts/plain_session.py", "scripts/plain_monitor.py", "scripts/plain_trace.py",
              "scripts/plain_profile.py", "scripts/plain_smoke.py", "scripts/plain_replay.py",
              "scripts/quiet.py", "scripts/audio_guard.py", "scripts/window_guard.py", "scripts/window_live.py",
              "assets/plain.html", "references/plain.md", "references/update.md", "references/portable.md"}
CORE = PLAIN_CORE | {"scripts/probe.py", "scripts/probe_build.py", "scripts/probe_source.py", "scripts/probe_target.py",
                     "scripts/probe_compat.py", "references/probe.md", "bridge/resources/fabric.mod.json"}


def script_file(name):
    return not (name.lower().startswith(("bridge/", "scripts/probe", "references/probe")) or
                name in {"references/bridge.md", "references/coop.md", "references/replay.md", "references/specialized.md"} or
                name.lower().endswith((".jar", ".java", ".class")))


def script_edition(m):
    return {**m, "edition":"plain", "files":{n:v for n,v in m["files"].items() if script_file(n)}}


def encode(m):
    return (json.dumps(m, ensure_ascii=False, indent=2)+"\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (not req.full_url.startswith(ORIGIN+"/releases/download/") or
            target.scheme != "https" or target.netloc not in
            {"release-assets.githubusercontent.com","objects.githubusercontent.com"}):
            raise OSError("unexpected-redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, seconds):
    # Bound wall time even on DNS failure. The worker never writes to disk.
    result = []
    def read():
        try:
            req = urllib.request.Request(url, headers={"User-Agent":"CoTick-updater","Cache-Control":"no-cache"})
            with urllib.request.build_opener(ReleaseRedirect()).open(req, timeout=seconds) as response:
                data = response.read(limit+1)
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


def header(m):
    return (isinstance(m,dict) and m.get("schema")==1 and type(m.get("revision")) is int and
            m["revision"] > 0 and re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}",m.get("version","")))


def parse(raw):
    m = json.loads(raw)
    files = m["files"]
    edition = m.get("edition","full")
    core = PLAIN_CORE if edition=="plain" else CORE
    if (not header(m) or not isinstance(files,dict) or edition not in preference.MODES or
        not core <= files.keys() or len(files)>256):
        raise ValueError("invalid-manifest")
    for name, sha in files.items():
        if (name not in {"SKILL.md","agents/openai.yaml","bridge/resources/fabric.mod.json"} and
            not re.fullmatch(r"(?:assets/[A-Za-z0-9_-]+\.html|scripts/[A-Za-z0-9_-]+\.py|references/[A-Za-z0-9_-]+\.md)",name)
            or not re.fullmatch("[0-9a-f]{64}",sha)):
            raise ValueError("invalid-file")
    # The 3.1.1 plain migration removes bridge/ only. It may leave builder
    # scripts in this local manifest until the first channel sync. unpack() is strict.
    if len({n.casefold() for n in files})!=len(files):
        raise ValueError("ambiguous-path")
    return m


def pointer(raw, mode):
    p = json.loads(raw)
    if (not header(p) or p.get("mode")!=mode or type(p.get("size")) is not int or
        not 1 <= p["size"] <= MAX_ZIP or
        not all(re.fullmatch("[0-9a-f]{64}",p.get(k,"")) for k in ("sha256","manifest_sha256"))):
        raise ValueError("invalid-channel")
    return p


def filename(version, mode):
    return "CoTick-"+version+("-Plain" if mode=="plain" else "")+".zip"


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


def unpack(data, p):
    if len(data)!=p["size"] or digest(data)!=p["sha256"]:
        raise ValueError("archive-checksum")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        prefix = "cotick/"
        if (len(z.infolist())>257 or len(z.namelist())!=len(set(z.namelist())) or
            sum(item.file_size for item in z.infolist()) > 16*1024*1024 or
            z.getinfo(prefix+INDEX).file_size>65536):
            raise ValueError("invalid-size")
        raw = z.read(prefix+INDEX)
        new = parse(raw)
        if (digest(raw)!=p["manifest_sha256"] or new.get("edition","full")!=p["mode"] or
            new["revision"]!=p["revision"] or new["version"]!=p["version"] or
            (p["mode"]=="plain" and not all(map(script_file,new["files"]))) or
            set(z.namelist())!={prefix+n for n in [INDEX,*new["files"]]}):
            raise ValueError("edition-mismatch")
        payload = {}
        for n, expected in new["files"].items():
            content = z.read(prefix+n)
            if digest(content)!=expected:
                raise ValueError("checksum-mismatch")
            payload[n] = content
    return new, raw, payload


def apply(base, old, new, index, payload):
    """Stage in the same directory, recheck collisions and roll back failed writes."""
    previous, wanted = old["files"], new["files"]
    paths = previous.keys() | wanted.keys()
    changed = sorted(n for n in paths if previous.get(n)!=wanted.get(n))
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


def state(mode):
    return {"mode":mode} if mode else {"status":"needs_choice","question":preference.QUESTION}


def update(base=ROOT, check_only=False, offline=False):
    mode = preference.current()
    if not mode:
        return state(None)
    if offline or os.environ.get("COTICK_NO_UPDATE")=="1":
        return {"status":"skipped","mode":mode,"reason":"disabled"}
    base = base.resolve(strict=True)
    clean(base,{INDEX})
    local_raw = (base/INDEX).read_bytes()
    local = parse(local_raw)
    p = pointer(fetch(REMOTE+mode+".json",2048,2.5),mode)
    current = local.get("edition","full")
    here = {"mode":mode,"version":local["version"],"revision":local["revision"]}
    if current==mode and (local["revision"]>p["revision"] or
                         (local["revision"]==p["revision"] and digest(local_raw)==p["manifest_sha256"])):
        return {"status":"current",**here}
    # A previous edition may have its own revision sequence. Never downgrade within a channel.
    result = {k:p[k] for k in ("mode","version","revision")}
    if check_only:
        return {"status":"available",**result}
    if (base/".git").exists():
        return {"status":"skipped",**here,"reason":"protected-checkout"}
    ensure_unmodified(base,local,local)
    name = filename(p["version"],mode)
    data = fetch(f"{ORIGIN}/releases/download/v{p['version']}/{name}",p["size"],20)
    new, raw, payload = unpack(data,p)
    if preference.current()!=mode:
        raise ValueError("mode-changed")
    apply(base,local,new,raw,payload)
    return {"status":"updated",**result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--choose",choices=preference.MODES,help="记住用户明确选择的模式，可改选")
    select.add_argument("--show",action="store_true",help="仅查看偏好，离线")
    select.add_argument("--reset",action="store_true",help="忘记本机选择，离线")
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    if args.reset:
        preference.reset()
    if args.show or args.reset:
        mode = preference.current()
        return {"status":"selected",**state(mode)}
    if args.choose:
        preference.save(args.choose)
    return update(check_only=args.check_only,offline=args.offline)


if __name__=="__main__":
    try:
        result = main()
    except Exception as exc:
        reason = str(exc) if type(exc) in (ValueError,OSError) and re.fullmatch(r"[a-z-]+",str(exc)) else type(exc).__name__
        result = {"status":"skipped","mode":preference.current(),"reason":reason}
    print(json.dumps(result,ensure_ascii=False))
