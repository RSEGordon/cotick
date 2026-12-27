"""Offline checks. No real windows, accounts, installed games, or downloads."""
import csv
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import plain
from plain_monitor import classify,CursorGuard,Files
import plain_profile as profile
import plain_replay as replay
import plain_trace as trace
from plain_session import Plain,init,append
from observe import Cursor
import update
import winlocal


class Cases(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()

    def archive(self,files,name="a.zip"):
        path=self.root/name
        with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_DEFLATED) as z:
            for k,v in files.items():z.writestr(k,v)
        return path

    def test_separate_sources(self):
        f=self.archive({"client/metrics/ticking.csv":"@tick,ticktime\n1,16000000\n3,21000000\n",
            "server/metrics/ticking.csv":"@tick,ticktime\n1,51000000\n",
            "client/metrics/jvm.csv":"@tick,heap MiB\n1,410.5\n2,9000\n3,420.5\n",
            "client/profiling.txt":"Time span: 10000 ms\nTick span: 650 ticks\n[01] |   frameLimiter(500/1) - 12.80%/11.80%",
            "server/profiling.txt":"Time span: 10000 ms\nTick span: 200 ticks\n[00] nextTickWait(200/1) - 87.50%/87.50%",
            "system.txt":"PRIVATE","server/modules.txt":"PRIVATE","../ignored.txt":"PRIVATE"})
        data=profile.parse(f)
        self.assertEqual(data["summary"]["client"]["p50_ms"],18.5)
        self.assertEqual(data["summary"]["server"]["max_ms"],51)
        self.assertEqual(data["summary"]["client"]["missing_indices"],1)
        self.assertEqual(data["summary"]["client"]["peak_heap_mib"],420.5)
        self.assertEqual(data["summary"]["server"]["cycles_per_second"],20)
        self.assertEqual(data["summary"]["server"]["nextTickWait_share_pct"],87.5)
        self.assertEqual(data["summary"]["client"]["frameLimiter_share_pct"],11.8)
        self.assertNotIn("PRIVATE",json.dumps(data))
        self.assertFalse((self.root.parent/"ignored.txt").is_file())

    def test_client_only_and_compare(self):
        a=self.archive({"root/client/metrics/ticking.csv":"@tick,ticktime\n1,12000000\n"})
        b=self.archive({"client/metrics/ticking.csv":"@tick,ticktime\n1,11000000\n"},"b.zip")
        out=profile.analyze(a,b,self.root/"view.html",self.root/"points.csv")
        self.assertNotIn("server",out["profiles"][0])
        self.assertEqual(out["delta_B_minus_A"]["client"]["p95_ms"],-1)
        with (self.root/"points.csv").open(encoding='utf-8-sig') as f:rows=list(csv.reader(f))
        self.assertEqual(len(rows),3)
        self.assertEqual(len({len(r) for r in rows}),1)
        with self.assertRaises(ValueError):profile.analyze(a,html=self.root/"view.html")

    def test_invalid_and_untrusted_data(self):
        for i,content in enumerate(("x,y\n1,10","@tick,ticktime\n1,nan","@tick,ticktime\n1,-40",
                                     "@tick,ticktime\n1,1\n1,2","@tick,ticktime\n2,2\n1,1","@tick,ticktime\n")):
            with self.assertRaises(ValueError):profile.parse(self.archive({"client/metrics/ticking.csv":content},f"{i}.zip"))
        with self.assertRaises(ValueError):profile.parse(self.archive({"system.txt":"not performance data"}))
        path=self.root/"bad.zip"
        path.write_bytes(b"PK!")
        with self.assertRaises(zipfile.BadZipFile):profile.parse(path)

    def test_safe_export(self):
        out=self.root/"page.html"
        profile.export({"events":[{"note":"</script><script>alert(7)</script>"}]},out)
        self.assertNotIn("</script><script>alert(7)",out.read_text(encoding="utf-8"))

    def test_no_history_and_rotation(self):
        p=self.root/"latest.log"
        p.write_bytes(b"old\npartial")
        c=Cursor(p)
        with p.open("ab") as log:log.write(b" line\nnew\nhalf")
        self.assertEqual(c.poll()[1],[b"new"])
        p.write_bytes(b"rotated\n")
        self.assertEqual(c.poll(),(True,[b"rotated"]))
        (self.root/"old.png").write_bytes(b"1")
        files=Files(self.root,"png",True)
        new=self.root/"new.png"
        new.write_bytes(b"2")
        files.timestamp=None
        self.assertEqual(files.scan(),[new])
        self.assertEqual(files.scan(),[])

    def test_log_minimization(self):
        self.assertIsNone(classify("[Foo/ERROR]: [CHAT] unwanted"))
        self.assertIsNone(classify("[Foo/WARN]: authorization example"))
        self.assertEqual(classify("[Foo/ERROR]: server42"),"error")
        self.assertEqual(classify("[Foo/ERROR]: Failed to fetch user properties",True),"offline-auth")
        self.assertEqual(classify("[Foo/ERROR]: Negative index in crash report handler (1/2)"),"report-index-error")
        self.assertEqual(classify("[Server thread/WARN]: Can't keep up!"),"behind")

    def test_trace_input_and_privacy(self):
        raw="[12:00:00] [Server thread/INFO]: [Not Secure] [CoTick] CT-id player 21 [1.5d,2.0d,3.25d]|[0.0d,-7.8E-2d,0.0d]|[90.0f,0.0f]|1"
        point=trace.decode(raw,"id",1000)
        self.assertNotIn("actions",point)
        self.assertEqual(point["vy"],-.078)
        self.assertEqual(trace.decode(raw+"|[1,0,0,0,1,0,0]","id",1000)["actions"],["forward","jump"])
        self.assertIsNone(trace.decode(raw,"wrong",1000))
        self.assertIsNone(trace.decode(raw.replace("1.5d","NaN"),"id",1000))
        self.assertIsNone(trace.decode(raw.replace("Server thread","Render thread"),"id",1000))
        self.assertIsNone(trace.decode(raw.replace("CoTick","CHAT"),"id",1000))
        self.assertIsNone(trace.decode(raw+"|[1,1]","id",1000))
        self.assertIsNone(trace.decode(raw+" secret","id",1000))
        second=dict(point,tick=24,z=8.25)
        m=trace.summary([point,second])["player"]
        self.assertEqual((m["discontinuities"],m["net_blocks"],m["max_step_blocks"]),(1,5,0))

    def test_pack_limited_to_new_world(self):
        with self.assertRaises(ValueError):trace.install(self.root,{"scene":"copy","trace":"a"*16})
        for ver,major in (("1.21.1",48),("1.21.7",81),("26.2",107)):
            root=self.root/ver
            trace.install(root,{"scene":"flat","trace":"a"*16,"minecraft":ver,"pack_version":[major,0]})
            pred=root/"datapacks/cotick_trace/data/cotick/predicate/forward.json"
            self.assertEqual(pred.exists(),ver!="1.21.1")
            if pred.exists():
                self.assertIn("minecraft:type_specific/player" if ver=="26.2" else "type_specific",json.loads(pred.read_bytes())["predicate"])

    def test_guard_needs_real_loss(self):
        guard=CursorGuard()
        lost=dict(matched=True,foreground=False,visible=True,minimized=False,cursorScope="matches-game")
        for _ in range(5):self.assertFalse(guard.needs_minimize(lost,True))
        self.assertFalse(guard.needs_minimize(dict(lost,foreground=True),False))
        self.assertFalse(guard.needs_minimize(lost,False))
        self.assertFalse(guard.needs_minimize(lost,True))
        self.assertFalse(guard.needs_minimize(dict(lost,cursorScope="other-bounds"),True))
        self.assertEqual([guard.needs_minimize(lost,True) for _ in range(4)],[False,False,True,False])

    def test_attach_lifecycle(self):
        g=self.root/"source"
        g.mkdir()
        s=init(self.root/"record",{"game":str(g),"pid":31,"created":8,"hwnd":32},True)
        s.save(phase="USER")
        with patch.object(winlocal,"live",return_value=True),patch.object(Plain,"window",return_value={"foreground":False,"cursorScope":"desktop"}):
            self.assertTrue(s.back(True)["verified"])
            self.assertTrue(s.stop()["detachedOnly"])
        self.assertEqual(list(g.iterdir()),[])
        self.assertEqual(Plain(s.root).meta["phase"],"CLOSED")
        (s.root/".cotick-plain").write_text("b"*32)
        with self.assertRaises(ValueError):Plain(s.root)

    def test_ownership_and_marker(self):
        root=self.root/"run"
        game=root/"game"
        game.mkdir(parents=True)
        s=init(root,dict(game=str(game),scene="flat",pid=11,created=31))
        s.save(phase="USER")
        with patch.object(winlocal,"live",return_value=True):
            with self.assertRaises(ValueError):s.stop()
            with self.assertRaises(ValueError):s.back(False)
        append(root/"events.jsonl",{"ms":14000,"kind":"mark"})
        for ms in range(8000,20001,500):
            append(root/"samples.jsonl",{"ms":ms,"rss_mib":20.0})
        self.assertFalse(plain.report(s)["focus"]["complete"])
        self.assertTrue(plain.report(s,before=4)["focus"]["complete"])
        with self.assertRaises(ValueError):plain.report(s,html=game/"file.html")

    def test_replay_is_bounded(self):
        rows=[{"actor":"player","tick":i,"actions":[] if i<3 else ["forward"]} for i in range(9)]
        plan=replay.select(rows)
        self.assertEqual((plan["first"],len(plan["frames"])),(3,6))
        self.assertTrue(replay.comparison(plan,rows)["sameActions"])
        self.assertEqual(replay.comparison(plan,rows[:-1])["mismatchedTicks"],1)
        with self.assertRaises(ValueError):replay.select(rows[:5]+rows[6:])
        with self.assertRaises(ValueError):replay.select(rows,limit=161)
        with self.assertRaises(ValueError):replay.checked(["quit"])
        events=[]
        with patch.object(replay.time,"sleep"):
            replay.play(plan,lambda vk,d:events.append((vk,d)))
        self.assertEqual(events,[(ord("W"),True),(ord("W"),False)])

    def test_script_edition_update(self):
        base=self.root/"lite"
        files={n:b"v1" for n in update.CORE|update.PLAIN_CORE}
        files.update({"assets/CoTick-test.jar":b"jar","bridge/src/Example.java":b"java"})
        def manifest(rev):
            return {"version":"3.1.0","schema":1,"revision":rev,"files":{k:update.digest(b) for k,b in files.items()}}
        old=update.script_edition(manifest(1))
        for n in old["files"]:
            path=base/n;path.parent.mkdir(exist_ok=True,parents=True);path.write_bytes(files[n])
        (base/update.INDEX).write_bytes(update.encode(old))
        (base/"custom.txt").write_text("private")
        files["SKILL.md"]=b"v2"
        fresh=update.encode(manifest(2))
        data=self.archive({"cotick-main/"+k:v for k,v in {**files,update.INDEX:fresh}.items()})
        with patch.dict(os.environ,{"COTICK_NO_UPDATE":"0"}),patch.object(update,"fetch",side_effect=[fresh,data.read_bytes()]) as get:
            self.assertEqual(update.update(base)["status"],"updated")
            self.assertEqual(get.call_count,2)
        self.assertEqual((base/"SKILL.md").read_bytes(),b"v2")
        self.assertFalse((base/"bridge").exists())
        self.assertFalse(list(base.rglob("*.jar")))
        self.assertEqual((base/"custom.txt").read_text(),"private")
        self.assertEqual(update.parse((base/update.INDEX).read_bytes())["edition"],"plain")
        old["files"]["assets/extra.jar"]="1"*64
        with self.assertRaises(ValueError):update.parse(update.encode(old))

    def test_private_replay_bindings(self):
        import runtime
        root=self.root/"experiment"
        game=root/"game"
        game.mkdir(parents=True)
        options=game/"options.txt"
        options.write_text("fullscreen:false\n",encoding="utf8")
        s=init(root,{"game":str(game),"scene":"flat","options_hash":runtime.sha(options)},private=True)
        start=options.read_bytes()
        self.assertEqual(replay.prepare_bindings(s,{"frames":[["forward"]]}),{})
        self.assertEqual(start,options.read_bytes())
        plan={"frames":[["sneak"],["forward"]],"first":3}
        self.assertEqual(replay.prepare_bindings(s,plan),{"sneak":"key.keyboard.y"})
        self.assertIn("key_key.sneak:key.keyboard.y",options.read_text("utf8"))
        self.assertEqual(s.refresh().meta["options_hash"],runtime.sha(options))
        s.save(phase="TEST")
        with self.assertRaises(ValueError):replay.prepare_bindings(s,plan)
        expected=replay.comparison(plan,[{"actor":"player","tick":4,"actions":["forward"]}])
        self.assertEqual(expected["missingActions"],["sneak"])
        self.assertFalse(expected["sameActions"])

    def test_replay_never_rebinds_interactive_client(self):
        root=self.root/"interactive"
        game=root/"game"
        game.mkdir(parents=True)
        s=init(root,{"game":str(game),"scene":"flat"})
        with self.assertRaises(ValueError):replay.prepare_bindings(s,{"frames":[["sneak"]]})
        self.assertFalse((game/"options.txt").exists())


if __name__=="__main__":unittest.main()
