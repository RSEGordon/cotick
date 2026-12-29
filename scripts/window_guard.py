"""Per-launch Windows mouse policy. Only a new CoTick gameDir gets a private LWJGL binding.

Keep the native library, Minecraft, the game profile and installed library untouched.
Never call ClipCursor or move the user's pointer from Python.
"""
from __future__ import annotations
import hashlib
import io
import os
from pathlib import Path
import struct
import time
import zipfile

from runtime import check,clean,sha

OWNER = "org/lwjgl/glfw/GLFW"
MEMBER = OWNER+".class"
MOUSE = {"glfwSetInputMode":"(JII)V","glfwSetCursorPos":"(JDD)V"}
CURSOR,RAW = 0x33001,0x33005
TAG = "[CoTickWindow]"
# Only the exact public Java binding is adapted. A vendor rebuild needs its own validation.
BINDINGS = {
    "9ed75d9980c66e0df8138fbca9bf4623c18fedbab9599b16ac989a1e25e8a40f":"3.3.3",
    "f32400d666ab0de59cdabb5d87f8ecf58773afca6e75fa40211e83ef5b84ea77":"3.4.1",
}


def u2(*v):
    return struct.pack(">"+"H"*len(v),*v)


def u4(value):
    return struct.pack(">I",value)


class Binding:
    """Small reader for the two vetted GLFW class files. Leave the original method bodies intact."""
    def __init__(self,data):
        self.version = BINDINGS.get(hashlib.sha256(data).hexdigest())
        check(self.version,"未验证的 LWJGL GLFW 绑定，未启动游戏。请先核对版本与鼠标策略")
        src = io.BytesIO(data)
        def take(n):
            raw = src.read(n)
            check(len(raw)==n,"GLFW class 不完整")
            return raw
        def integer(n=2):
            return int.from_bytes(take(n),"big")
        self.header = take(8)
        count = integer()
        self.text = {}
        self.pool = []
        sizes = {3:4,4:4,5:8,6:8,7:2,8:2,9:4,10:4,11:4,12:4,15:3,16:2,17:4,18:4,19:2,20:2}
        while len(self.pool)+1<count:
            start = src.tell()
            tag = integer(1)
            if tag==1:
                self.text[len(self.pool)+1] = take(integer()).decode("utf8","replace")
            else:
                take(sizes[tag])
            self.pool.append(data[start:src.tell()])
            if tag in (5,6):
                self.pool.append(b"")
        start = src.tell()
        take(6)
        take(2*integer())
        self.identity = data[start:src.tell()]

        def table():
            result = []
            for _ in range(integer()):
                start = src.tell()
                take(6)
                for _ in range(integer()):
                    take(2)
                    take(integer(4))
                result.append(data[start:src.tell()])
            return result
        self.fields = table()
        self.methods = table()
        self.tail = src.read()

    def add(self,entry):
        self.pool.append(entry)
        return len(self.pool)

    def utf(self,name):
        raw = name.encode("ascii")
        return self.add(b"\x01"+u2(len(raw))+raw)

    def ref(self,owner,name,desc,field=False):
        cls = self.add(b"\x07"+u2(self.utf(owner)))
        typ = self.add(b"\x0c"+u2(self.utf(name),self.utf(desc)))
        return u2(self.add((b"\x09" if field else b"\x0a")+u2(cls,typ)))

    def ldc(self,value):
        entry = b"\x03"+u4(value) if isinstance(value,int) else b"\x08"+u2(self.utf(value))
        return b"\x13"+u2(self.add(entry))  # ldc_w

    def add_method(self,flags,name,desc,code,stack,slots,frames=()):
        # Guard branches only target an empty stack with unchanged locals.
        attrs = u2(0)
        if frames:
            deltas = bytes(now-prev-1 for prev,now in zip((-1,*frames),frames))
            check(max(deltas)<64,"GLFW 策略分支长度异常")
            body = u2(len(frames))+deltas
            attrs = u2(1,self.utf("StackMapTable"))+u4(len(body))+body
        body = u2(stack,slots)+u4(len(code))+code+u2(0)+attrs
        self.methods.append(u2(flags,self.utf(name),self.utf(desc),1,self.utf("Code"))+u4(len(body))+body)

    def separate(self,name,desc,access=0x100a):
        matches = []
        for i,m in enumerate(self.methods):
            flags,n,d = struct.unpack(">HHH",m[:6])
            if self.text.get(n)==name and self.text.get(d)==desc:
                matches.append((i,flags,m))
        check(len(matches)==1 and matches[0][1]==9,"GLFW 方法不匹配 "+name)
        i,_,m = matches[0]
        self.methods[i] = u2(access,self.utf("cotick$"+name))+m[4:]
        return b"\xb8"+self.ref(OWNER,"cotick$"+name,desc)

    def note(self,label):
        """Report only the first blocked request of each kind. No coordinates or key values."""
        key = "cotick$seen"+label
        self.fields.append(u2(0x100a,self.utf(key),self.utf("Z"),0))
        seen = self.ref(OWNER,key,"Z",True)
        body = (b"\x04\xb3"+seen+b"\xb2"+self.ref("java/lang/System","out","Ljava/io/PrintStream;",True)
                +self.ldc(TAG+" blocked "+label)+b"\xb6"+self.ref("java/io/PrintStream","println","(Ljava/lang/String;)V"))
        code = b"\xb2"+seen+b"\x9a"+u2(3+len(body))+body
        self.add_method(0x100a,"cotick$note"+label,"()V",code+b"\xb1",2,0,(len(code),))
        return b"\xb8"+self.ref(OWNER,"cotick$note"+label,"()V")

    def private_mouse(self):
        start = self.separate("glfwInit","()Z")
        proof = (b"\xb2"+self.ref("java/lang/System","out","Ljava/io/PrintStream;",True)
                 +self.ldc(TAG+" private loaded")+b"\xb6"+self.ref("java/io/PrintStream","println","(Ljava/lang/String;)V"))
        self.add_method(9,"glfwInit","()Z",proof+start+b"\xac",2,0)
        # In an unattended desktop there is NO path to native pointer warping.
        self.separate("glfwSetCursorPos","(JDD)V")
        self.add_method(9,"glfwSetCursorPos","(JDD)V",self.note("warp")+b"\xb1",0,6)
        # if (mode == GLFW_CURSOR || mode == GLFW_RAW_MOUSE_MOTION) { note(); return; }
        # forward every other mode including sticky keys, mouse buttons and lock-key reporting.
        original = self.separate("glfwSetInputMode","(JII)V")
        forward = b"\x1e\x1c\x1d"+original+b"\xb1"  # lload_0, iload_2, iload_3
        code = (b"\x1c"+self.ldc(CURSOR)+b"\x9f"+u2(10+len(forward))+
                b"\x1c"+self.ldc(RAW)+b"\x9f"+u2(3+len(forward))+forward)
        self.add_method(9,"glfwSetInputMode","(JII)V",code+self.note("mode")+b"\xb1",4,4,(len(code),))

    def encode(self):
        return (self.header+u2(len(self.pool)+1)+b"".join(self.pool)+self.identity+
                u2(len(self.fields))+b"".join(self.fields)+u2(len(self.methods))+b"".join(self.methods)+self.tail)

    def live_mouse(self):
        # Public API wrappers delegate to a local, source-built window policy.
        # The original implementations remain package-private in this run only.
        signatures = {
            "glfwInit":("()Z",b"",1,0,b"\xac"),
            "nglfwCreateWindow":("(IIJJJ)J",b"\x1a\x1b\x20\x16\x04\x16\x06",8,8,b"\xad"),
            "glfwSetInputMode":("(JII)V",b"\x1e\x1c\x1d",4,4,b"\xb1"),
            "glfwSetCursorPos":("(JDD)V",b"\x1e\x28\x18\x04",6,6,b"\xb1"),
            "glfwPollEvents":("()V",b"",0,0,b"\xb1"),
            "glfwSetWindowMonitor":("(JJIIIII)V",b"\x1e\x20\x15\x04\x15\x05\x15\x06\x15\x07\x15\x08",9,9,b"\xb1"),
        }
        for name in ("glfwShowWindow","glfwRestoreWindow","glfwFocusWindow","glfwDestroyWindow"):
            signatures[name]=("(J)V",b"\x1e",2,2,b"\xb1")
        for name,(desc,loads,stack,slots,ret) in signatures.items():
            self.separate(name,desc,0x0008)
            helper=self.ref("org/lwjgl/glfw/CoTickWindow",name,desc)
            self.add_method(9,name,desc,loads+b"\xb8"+helper+ret,stack,slots)


def library(cp):
    items = [Path(p) for p in cp.split(os.pathsep)]
    found = []
    for i,path in enumerate(items):
        if not path.name.startswith("lwjgl-glfw-") or "natives" in path.name:
            continue
        with zipfile.ZipFile(clean(path)) as z:
            if MEMBER in z.NameToInfo:
                found.append(i)
    check(len(found)==1,"需要唯一的本机 LWJGL GLFW 绑定")
    return items,found[0]


def protected_binding(game,cp,mods=(),live_jdk=None):
    """Replace one classpath entry, not a second version in mods or a global JVM option."""
    game = clean(game)
    check((game/".cotick-plain").is_file() and not (game/"client.log").exists(),"只在专用新实例启用鼠标保护")
    folder = clean(game/"temp"/"cotick-window")
    folder.mkdir(exist_ok=False)
    paths,index = library(cp)
    src = paths[index]
    for path in [*paths,*mods]:
        if path==src:continue
        with zipfile.ZipFile(clean(path)) as other:
            check(MEMBER not in other.NameToInfo,"检测到第二份 GLFW 绑定，无法确认鼠标保护来源")
    dest = folder/src.name
    check(";" not in str(dest),"实验路径中不能有分号")
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        check(names.count(MEMBER)==1 and not any(n.endswith("/"+MEMBER) or
              n.upper().endswith((".SF",".RSA",".DSA",".EC")) for n in names),"绑定有重复实现或签名，无法可靠隔离鼠标")
        binding = Binding(z.read(MEMBER))
        if live_jdk:
            binding.live_mouse()
        else:
            binding.private_mouse()
        changed = binding.encode()
        with zipfile.ZipFile(dest,"x") as out:
            for n in names:
                out.writestr(zipfile.ZipInfo(n),changed if n==MEMBER else z.read(n),compress_type=zipfile.ZIP_DEFLATED)
    paths[index] = dest
    if live_jdk:
        import window_live
        window_live.compile_policy(folder,dest,paths,Path(live_jdk))
    with zipfile.ZipFile(dest) as z:
        check(z.read(MEMBER)==changed and z.testzip() is None,"鼠标保护临时副本不完整")
    return os.pathsep.join(map(str,paths)),{"policy":"live" if live_jdk else "private","lwjgl":binding.version,
                                          "original":sha(src),"binding":sha(dest)}


class DesktopAudit:
    """Read from the caller's desktop throughout the test. Never record pointer coordinates."""
    def __init__(self):
        self.count = self.restricted = self.unavailable = 0
        self.last = self.first = None
        self.last_ts = self.max_gap_ms = 0

    def sample(self):
        import winlocal
        now = time.monotonic()
        info = winlocal.cursor_info()
        if self.count:
            self.max_gap_ms = max(self.max_gap_ms,round((now-self.last_ts)*1000))
        else:
            self.first = info
        self.last_ts = now
        self.last = info
        self.count += 1
        if info["cursorScope"]=="unavailable":
            self.unavailable += 1
        elif info["cursorScope"]!="desktop":
            self.restricted += 1

    def report(self):
        return {"samples":self.count,"restricted":self.restricted,"unavailable":self.unavailable,
                "start":self.first,"end":self.last,"maxGapMs":self.max_gap_ms,
                "clear":self.count>=2 and not (self.restricted or self.unavailable)}


def evidence(game,policy="private"):
    log = clean(Path(game)/"client.log")
    tags = [TAG+" "+item for item in (policy+" loaded","blocked mode","blocked warp")]
    flags = [False]*len(tags)
    if log.is_file():
        with log.open("rb") as f:
            for raw in f:
                if b"[CoTickWindow]" not in raw:continue
                for i,t in enumerate(tags):
                    flags[i] |= t.encode() in raw
                if all(flags):break
    return dict(zip(("loaded","blockedMode","blockedWarp"),flags))
