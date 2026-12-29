"""Session-bound commands and file receipts. A human takeover has its own priority slot."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as wt
import json
from pathlib import Path
import re
import secrets
import time
from runtime import check, clean, jsonfile, save, MOD_ID, MARKER, LEGACY_MARKER
import winlocal

def now_ms():
    return time.time_ns()//1000000


def tail(path, limit=65536):
    try:
        with path.open("rb") as src:
            start = max(0,src.seek(0,2)-limit)
            src.seek(start)
            if start:
                src.readline()
            return src.read()
    except FileNotFoundError:
        return b""


def complete_lines(raw):
    for line in raw.split(b"\n")[:-1]:
        try:
            record = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(record,dict):
            yield record


class Session:
    def __init__(self, path):
        self.root = clean(path)
        self.bus = clean(self.root/"bridge")
        self.acks = clean(self.bus/"ack")
        self.meta = jsonfile(clean(self.root/"session.json"))
        marker = MARKER if self.meta.get("tool_id")==MOD_ID else LEGACY_MARKER
        self.token = clean(self.root/marker).read_text(encoding="ascii").strip()
        check(re.fullmatch("[a-f0-9]{32}", self.token)
              and self.token==self.meta["session"] and Path(self.meta["run"]) == self.root
              and self.meta["minecraft"]=="26.2", "实例路径、版本或会话标记不匹配")
        check(self.acks.is_dir(), "无回执目录")

    def live(self):
        return winlocal.live(self.meta)

    def valid(self, row):
        return row.get("session")==self.token and row.get("pid")==self.meta["pid"]

    def parts(self, stream="ticks"):
        check(stream in ("ticks","server"),"未知时序流")
        return sorted(p for p in self.bus.glob(stream+"-*.jsonl") if re.fullmatch(stream+r"-\d{6}\.jsonl",p.name))

    def observer(self):
        try:
            report=jsonfile(self.bus/"observer.json")
            if self.valid(report):
                report.pop("session",None)
                report.pop("pid",None)
                report["online"]=report.get("running",False) and -500<=now_ms()-report["ms"]<=3500
                return report
        except (OSError,ValueError,KeyError,TypeError):
            pass
        return {"online":False}

    def latest(self):
        for p in self.parts()[-2:][::-1]:
            for row in reversed(list(complete_lines(tail(p,65536)))):
                if self.valid(row):
                    return row
        return None

    def status(self):
        row = self.latest() or {}
        alive = self.live()
        output = {k:v for k,v in row.items() if k!="session"}
        if "events" in output:
            output["events"]=[{k:v for k,v in e.items() if k!="session"} for e in output["events"]]
        output["monitor"]=self.observer()
        if self.meta.get("quiet"):
            import quiet
            output["quiet"]=quiet.status(self.root)
        output["pid"] = self.meta["pid"]
        output["live"] = alive
        output["age_ms"] = age = now_ms()-row["ms"] if row else None
        output["fresh"] = bool(alive and age is not None and -500 <= age <= 2000)
        if alive and row:
            view = winlocal.window(self.meta["pid"],row["hwnd"])
            output["os"] = view
            output["cursorWarning"]=bool(output["fresh"] and
                (not view["foreground"] or row["mode"]!="USER") and
                (row["cursorLocked"] or view["cursorScope"]=="matches-game"))
            output["foregroundVerified"] = bool(output["fresh"] and view["foreground"] and row["visible"]
                                                 and row["focused"] and not row["iconified"] and not row["virtual"])
        return output

    def wait_ready(self, timeout):
        end = time.monotonic()+timeout
        while time.monotonic()<end:
            check(self.live(), f"进程已退出，检查 {self.root / 'client.log'}")
            row = self.latest()
            if row and now_ms()-row["ms"]<2000:
                menu = row.get("screen")=="TitleScreen" and not row.get("overlay")
                if row["mode"] != "AGENT" or row["ready"] or (menu and self.meta["scene"]=="menu"):
                    return self.status()
            time.sleep(.18)
        raise ValueError(f"未等到进场，检查 status 与 {self.root / 'client.log'}，保留本局")

    def queue(self, op, payload, timeout):
        check(self.live(), "进程已退出或 PID 创建时间不符，拒绝操作")
        state = self.latest()
        if op!="take":
            check(state and -500 <= now_ms()-state["ms"] <= 2000, "没有新鲜遥测，检查 client.log")
            if state["mode"]!="AGENT":
                check(op in ("mark","back"), "已交给用户或正在展示，只能读取、打标或在明确交还后 back")
            if op=="back":
                check(state["mode"]!="AGENT" and payload.get("released") is True, "仅明确交还后使用 back --released")
            if op in ("move","replay","vehicle"):
                check(not state.get("held"),"现场已暂停，先核查现场再明确 resume")
        check(1<=timeout<=55, "命令等待时间范围 1–55 秒")
        uid = secrets.token_hex(16)
        data = {**payload, "session":self.token, "op":op, "id":uid, "expires":now_ms()+int(timeout*1000),
                "epoch":(state or {}).get("epoch",-1)}
        slot = self.bus/("take.json" if op=="take" else "request.json")
        temp = self.bus/(uid+".tmp")
        save(temp,data)
        try:
            temp.rename(slot)  # exclusive on Windows. A queued command is never overwritten.
        except FileExistsError:
            temp.unlink(missing_ok=True)
            raise ValueError("该指令槽仍有未处理请求，先读 status 和回执") from None
        return uid

    def wait_ack(self, uid, timeout):
        path = self.acks/(uid+".json")
        until = time.monotonic()+timeout+.25
        while time.monotonic()<until:
            if path.is_file():
                ack = jsonfile(path)
                check(self.valid(ack) and ack["id"]==uid,"收到其他会话的回执")
                ack.pop("session")
                check(ack["result"]=="ok",f"客户端拒绝 {ack['op']} / {ack['result']}")
                return ack
            if not self.live() and not path.is_file():
                break
            time.sleep(.025)
        raise ValueError(f"未收到回执，结果未知，核对 status 和 {path}")

    def send(self, op, timeout=6, **payload):
        if op=="take" and self.meta.get("monitor") and not self.observer().get("online"):
            try:
                from observer import launch
                launch(self,wait=False)
            except OSError: pass
        if op=="stop":
            return self._stop(timeout)
        start = time.monotonic()
        if op=="vehicle":
            log=self.root/"client.log"
            with log.open("rb") as src:
                cursor=src.seek(0,2)
            summoned=re.compile(r"Summoned "+re.escape(payload["vehicle"])+r" \(entityId=(\d+)\b")
        uid = self.queue(op,payload,timeout)
        ack = self.wait_ack(uid,timeout)
        result = {"ack":ack}
        if op in {"take","view","back"}:
            end = time.monotonic()+(3.5 if op=="back" else 4.0)
            while True:
                view = self.status()
                if view.get("epoch",-1) >= ack["epoch"] and view.get("fresh"):
                    if view["mode"] != ack["mode"]:
                        result["changedAgain"]=True
                        break
                    if op=="back":
                        if (not view["visible"] and view["virtual"] and not view["cursorLocked"]
                            and view["os"]["matched"] and not view["os"]["visible"] and self.hold_ok(view)):
                            break
                    elif view.get("foregroundVerified"):
                        break
                if time.monotonic()>=end:
                    break
                time.sleep(.04)
            result["state"]=view
            result["verified"]=bool(view.get("fresh") and view.get("mode")==ack["mode"] and
                view.get("epoch")==ack["epoch"] and (view.get("foregroundVerified") if op!="back"
                else (not view["visible"] and view["virtual"] and not view["cursorLocked"]
                      and view["os"]["matched"] and not view["os"]["visible"] and self.hold_ok(view))))
            if not result["verified"] and op=="back":
                result["notice"]="核实控制权、隐藏状态与 monitor.hold 的两端位移，未确认暂停前不要继续操作。"
            elif not result["verified"]:
                result["notice"]="先核对窗口与控制权。若窗口可见但系统未给焦点，请点一下该窗口，勿自动抢回。"
        elif op in ("hold","resume"):
            end=time.monotonic()+3
            while True:
                state=self.status()
                matching=state.get("fresh") and state.get("epoch")==ack["epoch"] and state["tick"]>=ack["tick"]
                ok=matching and (self.frozen(state) and (not state["monitor"].get("online") or
                    state["monitor"].get("hold",{}).get("stable",False)) if op=="hold" else
                    not state.get("held") and not state.get("paused"))
                if ok or time.monotonic()>=end or state.get("epoch")!=ack["epoch"]: break
                time.sleep(.06)
            result.update(state=state,verified=bool(ok))
        elif op=="vehicle":
            end = time.monotonic()+8
            matched=None
            confirmed=False
            while True:
                row = self.latest() or {}
                if row.get("epoch")!=ack["epoch"] or not self.live():
                    break
                if matched is None:
                    with log.open("rb") as src:
                        src.seek(cursor)
                        found=summoned.search(src.read(1048576).decode("utf-8","replace"))
                        if found:
                            matched=int(found[1])
                if (matched is not None and row.get("vehicle") and row.get("server",{}).get("vehicle")
                        and matched==row["vehicle"]["entity"]==row["server"]["vehicle"]["entity"]
                        and row.get("flyme")):
                    confirmed=True
                    break
                if time.monotonic()>=end:
                    break
                time.sleep(.1)
            result["state"]=self.status()
            state=result["state"]
            result["verified"]=bool(confirmed and state["fresh"] and state.get("epoch")==ack["epoch"]
                and state.get("vehicle",{}).get("entity")==matched and state.get("server",{}).get("vehicle",{}).get("entity")==matched)
            if not result["verified"]:
                result["notice"]="仅收到请求回执，尚未核实乘坐。检查载具包、开发开关和 client.log。"
        elif op=="shot":
            png = self.root/"screenshots"/(uid+".png")
            end = time.monotonic()+10
            while not png.is_file() and time.monotonic()<end:
                time.sleep(.1)
            check(png.is_file() and png.read_bytes()[:8]==b"\x89PNG\r\n\x1a\n",f"截图未写完 {png}")
            result["png"]=str(png)
        result["elapsed_ms"]=round((time.monotonic()-start)*1000)
        return result

    @staticmethod
    def frozen(state):
        server=state.get("server") or {}
        return bool(state.get("held") and state.get("paused") and server.get("paused")
                    and -500<=state["ms"]-server["ms"]<2000)

    def hold_ok(self,state):
        if self.meta.get("on_return")!="hold" or not state.get("player"): return True
        health=state.get("monitor",{})
        if health.get("online"):
            return self.frozen(state) and health.get("hold",{}).get("stable",False)
        return self.frozen(state)

    def _stop(self,timeout):
        check(self.live(),"进程身份已变化")
        handle = winlocal.kernel.OpenProcess(0x1000,False,self.meta["pid"])
        check(handle,"无法持有进程句柄")
        try:
            uid = self.queue("stop",{},timeout)
            ack = self.wait_ack(uid,timeout)
            code = wt.DWORD()
            deadline = time.monotonic()+45
            while True:
                check(winlocal.kernel.GetExitCodeProcess(handle,c.byref(code)), "无法读取退出码")
                if code.value!=259:
                    break
                check(time.monotonic()<deadline, "仍在保存或退出，保留现场，检查 client.log")
                time.sleep(.2)
        finally:
            winlocal.kernel.CloseHandle(handle)
        log = tail(self.root/"client.log",131072).decode("utf-8","replace")
        saved = "All dimensions are saved" in log
        world = (self.root/"saves/Lab/level.dat").is_file()
        if self.meta.get("monitor"):
            until=time.monotonic()+8
            while time.monotonic()<until and self.observer().get("online"):
                time.sleep(.10)
        return {"ack":ack,"exit":code.value, "world":world,"save_log":saved,"monitor":self.observer(),
                "verified":code.value==0 and not self.live() and (not world or saved)}
