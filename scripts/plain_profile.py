"""Read native F3+L archives in memory. Retain named, numeric metrics only, never game reports."""
from __future__ import annotations
import csv
import io
import json
import math
from pathlib import Path
import re
import statistics
import zipfile
from plain_trace import COLUMNS, INPUTS

from runtime import check, clean, ROOT

STREAMS = ("client","server")
AUX = {
    "jvm.csv":{"heap MiB":"heap_mib"},
    "gpu.csv":{"gpuUtilization":"gpu_load"},
    "chunk_rendering.csv":{"lastViewDistance":"view_chunks","renderedChunks":"rendered_chunks","totalChunks":"total_chunks"},
    "chunk_rendering_dispatching.csv":{"toUpload":"to_upload","compileQueueSize":"compile_queue"}
}
FIELDS = [item for mapping in AUX.values() for item in mapping.values()]
MAX_ROWS = 100000
LIMIT = 32*1024*1024


def stats(rows):
    values=sorted(r["period_ms"] for r in rows)
    if not values:return None
    return {"samples":len(values),"mean_ms":round(statistics.fmean(values),4),
            "p50_ms":round(statistics.median(values),4),"p95_ms":values[math.ceil(len(values)*.95)-1],
            "max_ms":values[-1],"slowest_index":max(rows,key=lambda r:r["period_ms"])["index"],
            "over_100ms":sum(x>100 for x in values),"over_200ms":sum(x>200 for x in values)}


def parse(path):
    path=clean(path)
    check(path.is_file() and 0 < path.stat().st_size <= 128*1024*1024,"请选择有效的原版性能 ZIP（上限 128 MiB）")
    out={"streams":{},"summary":{}}
    with zipfile.ZipFile(path) as z:
        check(len(z.infolist())<=8192,"文件项过多")
        entries={}
        consumed=0
        for i in z.infolist():
            parts=i.filename.split("/")
            if i.is_dir() or len(parts)<2 or len(parts)>4 or any(x in ("",".","..") for x in parts):continue
            if len(parts)>=3 and parts[-2]=="metrics" and parts[-1] in {*AUX,"ticking.csv"}:
                side=parts[-3]
            elif parts[-1]=="profiling.txt":
                side=parts[-2]
            else:continue
            if side not in STREAMS:continue
            key=side,parts[-1]
            consumed+=i.file_size
            check(key not in entries and 0<i.file_size<=LIMIT and consumed<=LIMIT and not i.flag_bits&1
                  and i.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED),"性能文件重复、受保护或超出限制")
            entries[key]=i
        def text(side,item):
            with z.open(entries[side,item]) as f:
                buf=f.read(LIMIT+1)
                check(len(buf)<=LIMIT,"性能记录超出限制")
                return buf.decode("utf-8-sig","replace")
        def rows(side,item):
            reader=csv.DictReader(io.StringIO(text(side,item),newline=""),strict=True)
            header=reader.fieldnames or []
            check("@tick" in header and len(set(header))==len(header)<=64,"性能 CSV 列名异常")
            last=-1
            for count,row in enumerate(reader,1):
                check(count<=MAX_ROWS and None not in row and re.fullmatch(r"[0-9]{1,12}",row.get("@tick") or ""),"采样编号异常")
                tick=int(row["@tick"])
                check(tick>last,"同一路的采样编号须严格递增")
                last=tick
                yield tick,row
        for side in STREAMS:
            if (side,"ticking.csv") not in entries:continue
            data={}
            for tick,row in rows(side,"ticking.csv"):
                check(row.get('ticktime'),"缺少 ticktime")
                nanos=float(row["ticktime"])
                check(math.isfinite(nanos) and 0<=nanos<=3.6e12,"采样周期无效")
                data[tick]={"index":tick,"period_ms":round(nanos/1e6,6)}
            if not data:continue
            for name,cols in AUX.items():
                if (side,name) not in entries:continue
                for tick,row in rows(side,name):
                    if tick not in data:continue
                    for key,metric in cols.items():
                        try:value=float(row[key])
                        except (KeyError,ValueError,TypeError):continue
                        if math.isfinite(value) and 0<=value<=1e12:
                            data[tick][metric]=round(value,4)
            seq=list(data.values())
            summary=stats(seq)
            summary['missing_indices']=seq[-1]['index']-seq[0]['index']+1-len(seq)
            if (side,"profiling.txt") in entries:
                details=text(side,"profiling.txt")
                for key,pattern in (("duration_ms",r"^Time span: (\d{1,10}) ms"),("cycles",r"^Tick span: (\d{1,10}) ticks?")):
                    m=re.search(pattern,details,re.M)
                    if m:summary[key]=int(m[1])
                if summary.get("duration_ms") and summary.get("cycles"):
                    summary["cycles_per_second"]=round(summary["cycles"]*1000/summary["duration_ms"],2)
                # Only known vanilla section names. Never export dynamic world, mod or player names.
                for label in ("frameLimiter","nextTickWait","tick","render","gameRenderer","sound","scheduledExecutables"):
                    m=re.search(r"^\[0[01]\]\s+(?:\|\s+)?"+label+r"\([0-9/]+\) - [0-9.,]+%/([0-9.,]+)%",details,re.M)
                    if m:
                        try:v=float(m[1].replace(",","."))
                        except ValueError:continue
                        if 0<=v<=100:summary[label+"_share_pct"]=v
            heap=[row["heap_mib"] for row in seq if "heap_mib" in row]
            if heap:summary["peak_heap_mib"]=max(heap)
            out["streams"][side]=seq
            out["summary"][side]=summary
    check(out['streams'],"没有原版 client 或 server 的 metrics/ticking.csv")
    return out


def compare(a,b):
    """B minus A, with no alignment or imputation across independent recordings."""
    return {s:{k:round(b[s][k]-a[s][k],4) for k in ("p50_ms","p95_ms","mean_ms","max_ms","cycles_per_second")
               if k in a[s] and k in b[s]} for s in STREAMS if s in a and s in b}


def export(report,html=None,table=None):
    paths=[clean(p) for p in (html,table) if p]
    check(len(paths)==len(set(paths)) and all(not p.exists() for p in paths),"请指定互不相同的新报告路径")
    check(not html or Path(html).suffix.lower()==".html","网页使用 .html")
    check(not table or Path(table).suffix.lower()==".csv","表格使用 .csv")
    for p in paths:p.parent.mkdir(parents=True,exist_ok=True)
    if table:
        with clean(table).open("x",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            process=("ms","cpu_pct","rss_mib","foreground","minimized","cursor_warning","warnings","errors")
            coords=("game_tick",*COLUMNS,"ground",*INPUTS)
            writer.writerow(["series","signal","index","period_ms",*FIELDS,*process,*coords])
            for i,profile in enumerate(report.get("profiles",[]),1):
                for side in STREAMS:
                    for row in profile["streams"].get(side,[]):
                        writer.writerow([i,side,row["index"],row["period_ms"],*[row.get(k) for k in FIELDS],*[""]*(len(process)+len(coords))])
            for r in report.get("samples",[]):
                writer.writerow(["session","process",None,None,*[""]*len(FIELDS),*[r.get(k) for k in process],*[""]*len(coords)])
            for r in report.get("trace",[]):
                flags=[int(k in r["actions"]) for k in INPUTS] if "actions" in r else [None]*len(INPUTS)
                writer.writerow(["session",r["actor"],None,None,*[""]*len(FIELDS),r["ms"],*[""]*(len(process)-1),
                                 r["tick"],*[r.get(k) for k in COLUMNS],r.get("ground"),*flags])
    if html:
        raw=json.dumps(report,ensure_ascii=False,separators=(",",":"),allow_nan=False)
        raw=raw.replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
        template=(ROOT/"assets/plain.html").read_text(encoding="utf-8")
        check(template.count("__COTICK_DATA__")==1,"报告模板错误")
        with clean(html).open("x",encoding="utf-8") as f:
            f.write(template.replace("__COTICK_DATA__",raw))
    return {"files":[str(p) for p in paths]}


def analyze(first,second=None,html=None,table=None):
    profiles=[parse(first)]
    if second:profiles.append(parse(second))
    result={"profiles":[p["summary"] for p in profiles]}
    if second:result["delta_B_minus_A"]=compare(*result["profiles"])
    result.update(export({"profiles":profiles},html,table))
    return result
