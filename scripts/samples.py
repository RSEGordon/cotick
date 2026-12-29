"""Numeric readback remains available even after switching to the script-only channel."""
from __future__ import annotations
import math
from plain_session import Plain
from runtime import check, clean


def summarize(path, expected, since=None):
    """Keep only numeric samples, ignore an unfinished last line, and never infer coverage."""
    expected = set(expected)
    samples = {n:[] for n in expected}
    lost = invalid = previous = 0
    footer = "open"
    if path.is_file():
        check(path.stat().st_size<=64*1024**2,"数据超出本地探针上限")
        with clean(path).open("rb") as f:
            check(f.readline()==b"seq,wall_ms,begin_ns,duration_ns,signal,thread,value,lost\n","样本格式不符")
            for line in f:
                if not line.endswith(b"\n"):
                    break
                try:
                    row = line.decode("ascii").rstrip().split(",")
                    if row[0] in ("#closed","#capped"):
                        footer = row[0][1:]
                        lost = max(lost,int(row[1]))
                        continue
                    seq,wall,start,dt,signal,thread,value,missed = row
                    seq,wall,start,dt,thread,missed = map(int,(seq,wall,start,dt,thread,missed))
                    num = float(value) if value else None
                    if (signal not in expected or dt<0 or (num is not None and not math.isfinite(num))
                        or min(wall,thread,seq)<1 or missed<0):
                        raise ValueError()
                    if seq!=previous+1:
                        invalid += 1
                    previous = seq
                    lost = max(lost,missed)
                    if since is None or wall>=since:
                        samples[signal].append((dt,wall,num))
                except (ValueError,IndexError,OverflowError):
                    invalid += 1
    summary = {}
    missing = []
    for label,rows in sorted(samples.items()):
        if not rows:
            missing.append(label)
            continue
        rows.sort(key=lambda r:r[0])
        numbers = [r[2] for r in rows if r[2] is not None]
        n = len(rows)
        summary[label] = {"n":n,"p95_ms":round(rows[math.ceil(.95*n)-1][0]/1e6,5),
                          "max_ms":round(rows[-1][0]/1e6,5),"peakEnd_ms":rows[-1][1]}
        if numbers:
            summary[label]["values"] = {"n":len(numbers),"min":min(numbers),"max":max(numbers)}
    ok = bool(summary) and not missing and not lost and not invalid and footer!="capped"
    return {"verified":ok,"signals":summary,"missing":missing,"lost":lost,"invalid":invalid,"stream":footer}


def read(run,seconds=None):
    s = Plain(run)
    info = s.meta.get("probe")
    check(not s.attached and info,"该局没有按需探针。查看脚本记录请用 plain report")
    since = None
    if seconds is not None:
        import time
        check(0<seconds<=3600,"最近观察区间限 0–3600 秒")
        since = int((time.time()-seconds)*1000)
    result = summarize(s.game/"cotick-samples.csv",info["signals"],since)
    if not s.live() and result["stream"]!="closed":
        result["verified"] = False
    return result
