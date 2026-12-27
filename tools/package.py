"""Refresh the tracked release index and export a clean, installable cotick/ ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
from update import INDEX, digest, parse, encode, script_edition

def build(out=None,plain_out=None):
    paths = [ROOT/"SKILL.md", ROOT/"agents/openai.yaml"]
    for pattern in ("assets/*.html", "assets/CoTick-*.jar", "bridge/resources/*.json",
                    "bridge/src/**/*.java", "references/*.md", "scripts/*.py"):
        paths += [p for p in ROOT.glob(pattern) if p.is_file()]
    if len([p for p in paths if p.suffix==".jar"]) != 1:
        raise ValueError("Keep one CoTick JAR in assets/")
    files = {}
    for p in sorted(paths):
        if p.resolve()!=p or p.is_symlink() or p.name=="agent-lab-post.md":
            raise ValueError(f"Not a distributable file: {p.name}")
        blob = p.read_bytes()
        if p.suffix==".py":
            compile(blob.decode("utf-8"), p.name, "exec")
        files[p.relative_to(ROOT).as_posix()] = digest(blob)
    version = re.search(r'(?m)^  version: "([\d.]+)"$', (ROOT/"SKILL.md").read_text(encoding="utf-8"))[1]
    manifest = ROOT/INDEX
    prior = parse(manifest.read_bytes()) if manifest.exists() else {"revision":0}
    changed = prior.get("files") != files or prior.get("version") != version
    payload = {"schema":1, "version":version, "revision":prior["revision"]+int(changed), "files":files}
    encoded = encode(payload)
    parse(encoded)
    plain=script_edition(payload)
    parse(encode(plain))
    if changed:
        manifest.write_bytes(encoded)
    print("CoTick", version, "index", payload["revision"], "files", len(files), "changed", changed)
    for out,edition in ((out,payload),(plain_out,plain)):
        if not out:continue
        if out.suffix.lower() != ".zip":
            raise ValueError("Use a new .zip output path")
        out.parent.mkdir(exist_ok=True,parents=True)
        with zipfile.ZipFile(out,"x") as z:
            for k in sorted([*edition["files"], INDEX]):
                blob=encode(edition) if k==INDEX else (ROOT/k).read_bytes()
                if k!=INDEX and digest(blob)!=files[k]:
                    raise ValueError("Files changed while packaging")
                z.writestr(zipfile.ZipInfo("cotick/"+k),blob,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
        print(out.name,hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,help="New zip file. Omit to update the index only.")
    parser.add_argument("--plain-out",type=Path,help="Script-only zip, no bridge source or JAR.")
    args=parser.parse_args()
    build(args.out,args.plain_out)
