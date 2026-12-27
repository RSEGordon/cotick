"""Build two test-only client mods locally with the same CoTick classpath. No downloads."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=HERE.parents[1], help="CoTick folder containing scripts/")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--jdk", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--instance", type=Path)
    group.add_argument("--sandbox", type=Path)
    args = parser.parse_args()
    scripts = args.skill.resolve() / "scripts"
    if not (scripts / "cotick.py").is_file():
        parser.error("Set --skill to the folder containing CoTick's SKILL.md")
    sys.path.insert(0, str(scripts))
    import runtime

    info, cp = runtime.layout(args)
    javac = Path(info["java"]) / "bin" / "javac.exe"
    runtime.check(javac.is_file(), "JDK 25 with javac is required")
    out = runtime.clean(args.out)
    runtime.check(not out.exists(), "Choose a new --out directory")
    out.mkdir(parents=True)
    mixins = {"required": True, "minVersion": "0.8", "compatibilityLevel": "JAVA_25",
              "package": "demo.cotick", "client": ["ForwardDelay"], "injectors": {"defaultRequire": 1}}
    for suffix, version, delay in [("slow", "1.0.0", 340), ("fixed", "1.0.1", 0)]:
        meta = {"schemaVersion": 1, "id": "cotick_demo", "version": version,
                "name": "CoTick first-press experiment", "environment": "client",
                "mixins": ["cotick_demo.mixins.json"], "depends": {"minecraft": "26.2", "cotick": ">=3.0.0"}}
        target = out / ("first-press-" + suffix + ".jar")
        with tempfile.TemporaryDirectory(dir=out) as d:
            root = Path(d)
            config = root / "DelayConfig.java"
            config.write_text("package demo.cotick;\nfinal class DelayConfig { static final int MILLIS = "
                              + str(delay) + "; }\n", encoding="utf-8")
            subprocess.run([javac, "--release", "25", "-proc:none", "-encoding", "UTF-8", "-cp", cp,
                            "-d", root, HERE / "ForwardDelay.java", config], check=True)
            files = {"fabric.mod.json": json.dumps(meta).encode(),
                     "cotick_demo.mixins.json": json.dumps(mixins).encode()}
            for f in sorted(root.rglob("*.class")):
                files[f.relative_to(root).as_posix()] = f.read_bytes()
            with zipfile.ZipFile(target, "x") as jar:
                for name, data in files.items():
                    jar.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        print(target.name, "delay_ms", delay, "sha256", hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
