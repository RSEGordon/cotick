"""Build reproducible channel assets. No working trees, compiled mods, probes or preferences."""
from __future__ import annotations
import argparse
import io
import json
from pathlib import Path
import posixpath
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0,str(ROOT/"scripts"))
import update as u


def sources():
    paths = [ROOT/"SKILL.md", ROOT/"agents/openai.yaml", ROOT/"bridge/resources/fabric.mod.json"]
    for pattern in ("assets/*.html","references/*.md","scripts/*.py"):
        paths += list(ROOT.glob(pattern))
    files = {}
    for p in sorted(paths):
        if p.resolve()!=p or p.is_symlink() or p.name=="agent-lab-post.md":
            raise ValueError(f"Not a distributable file: {p.name}")
        blob = p.read_bytes()
        if p.suffix==".py":
            compile(blob.decode("utf-8"),p.name,"exec")
        files[p.relative_to(ROOT).as_posix()] = u.digest(blob)
    return files


def package(m):
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:
        for k in sorted([*m["files"],u.INDEX]):
            blob = u.encode(m) if k==u.INDEX else (ROOT/k).read_bytes()
            if k!=u.INDEX and u.digest(blob)!=m["files"][k]:
                raise ValueError("File changed during packaging")
            if k.endswith(".md"):
                for link in re.findall(r"\]\(([^)]+)\)",blob.decode("utf-8")):
                    target=link.split("#",1)[0]
                    if not target or target.startswith("https://"):
                        continue
                    dest=posixpath.normpath(posixpath.join(posixpath.dirname(k),target))
                    if dest not in m["files"] and dest!=u.INDEX:
                        raise ValueError(f"Missing packaged link in {k}: {link}")
            item = zipfile.ZipInfo("cotick/"+k)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item,blob,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    return out.getvalue()


def build(dest=None,only=None,check=False):
    files = sources()
    version = re.search(r'(?m)^  version: "([\d.]+)"$',(ROOT/"SKILL.md").read_text(encoding="utf-8"))[1]
    index = ROOT/u.INDEX
    prior = json.loads(index.read_bytes()) if index.exists() else {"revision":0}
    for mode in ("full","plain"):
        if only and mode!=only:
            continue
        channel = ROOT/"channels"/(mode+".json")
        prev = u.pointer(channel.read_bytes(),mode) if channel.exists() else {}
        revision = prev.get("revision",prior["revision"])
        m = {"schema":1,"version":version,"revision":revision,"files":files}
        if mode=="plain":
            m = u.script_edition(m)
        if u.digest(u.encode(m))!=prev.get("manifest_sha256"):
            m["revision"]+=1
        raw = u.encode(m)
        u.parse(raw)
        data = package(m)
        p = {"schema":1,"mode":mode,"version":version,"revision":m["revision"],
             "size":len(data),"sha256":u.digest(data),"manifest_sha256":u.digest(raw)}
        u.unpack(data,u.pointer(u.encode(p),mode))
        if check:
            if p!=prev or (mode=="full" and index.read_bytes()!=raw):
                raise ValueError("Stale index or ZIP mismatch: "+mode)
        else:
            channel.parent.mkdir(exist_ok=True)
            channel.write_bytes(u.encode(p))
            if mode=="full":
                index.write_bytes(raw)  # 3.1.1 migration and installations from the repository
        if dest:
            dest.mkdir(exist_ok=True,parents=True)
            output = dest/u.filename(version,mode)
            if output.exists() and output.read_bytes()!=data:
                raise FileExistsError(f"Refusing to replace {output}")
            if not output.exists():
                with output.open("xb") as f:
                    f.write(data)
        print(mode,version,"revision",m["revision"],"files",len(m["files"]),"bytes",len(data),p["sha256"])


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dest",type=Path,help="Emit ZIP(s) to this output directory")
    cli.add_argument("--only",choices=("plain","full"),help="Publish only this channel")
    cli.add_argument("--check",action="store_true",help="Check previously generated manifests without editing them")
    a = cli.parse_args()
    build(a.dest,a.only,a.check)
