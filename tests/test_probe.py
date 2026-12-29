"""No external dependencies and no game launch. Fixtures are generated in temporary directories."""
from __future__ import annotations
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import probe
import probe_build
import probe_source
import probe_target as target
import preference


def table(items):
    # A method-table fixture, deliberately not runnable as a Java class.
    def num(*values):
        return struct.pack(">"+"H"*len(values),*values)
    strings=[s.encode() for n,d,_ in items for s in (n,d)]
    pool = b"".join(b"\x01"+num(len(s))+s for s in strings)
    methods = b"".join(num(flags,2*i+1,2*i+2,0) for i,(_,_,flags) in enumerate(items))
    return b"\xca\xfe\xba\xbe"+num(0,65,len(strings)+1)+pool+num(1,0,0,0,0,len(items))+methods


class ProbeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        env=patch.dict(os.environ,{"COTICK_HOME":str(self.base/"config")})
        env.start()
        self.addCleanup(env.stop)
        preference.save("full")
        self.mod=self.base/"test.jar"
        self.game=self.base/"game.jar"
        self.path=self.base/"samples.csv"
        self.header="seq,wall_ms,begin_ns,duration_ns,signal,thread,value,lost\n"
        with zipfile.ZipFile(self.game,"x") as z:
            z.writestr("net/minecraft/client/Minecraft.class",table([("tick","()V",1),("runTick","(Z)V",1)]))
        with zipfile.ZipFile(self.mod,"x") as z:
            z.writestr("demo/Flight.class",table([("pitch","(F)F",9),("pitch","()D",1),
                                                 ("unused","(F)F",0x400),("isReady","()Z",9)]))
        self.plan={"java":21,"minecraft":"1.21.1","fabric":"0.15.11","mod":{"id":"testmod"},
                   "values":["axis"],"points":target.targets(self.game,[],[],["axis=demo.Flight#pitch(F)F"],self.mod)[1]}

    def test_search_class_then_method_and_direct_method(self):
        self.assertEqual(target.inspect(self.mod,None,"Flight")["items"],["demo.Flight"])
        self.assertEqual(target.inspect(self.mod,None,"pitch")["matches"],2)
        hits=target.inspect(self.mod,"demo.Flight","pitch",1)
        self.assertTrue(hits["truncated"])
        self.assertEqual(hits["kind"],"methods")
        self.assertEqual(target.inspect(self.mod,"demo.Flight","unused")["items"],[])

    def test_resolve_exact_signature_and_static(self):
        self.assertTrue(target.resolve(self.mod,"demo.Flight","pitch","(F)F"))
        self.assertFalse(target.resolve(self.mod,"demo.Flight","pitch","()D"))
        with self.assertRaisesRegex(ValueError,"候选"):
            target.resolve(self.mod,"demo.Flight","pitch","()V")
        with self.assertRaisesRegex(ValueError,"没有"):
            target.resolve(self.mod,"demo.Wrong","pitch","()V")

    def test_missing_or_unsafe_request(self):
        for hooks in (["roll=demo.Flight#pitch"],["x=demo.Flight#pitch(F)F\nbad"],
                      ["x=demo.Flight#pitch(F)F","y=demo.Flight#pitch(F)F"],
                      ["client=demo.Flight#pitch(F)F"],["x=demo.Flight#pitch()D","x=demo.Flight#isReady()Z"]):
            with self.assertRaises(ValueError):
                target.targets(self.game,[],[],hooks,self.mod)
        for selection in ([],["frame","frame"],["all"]):
            with self.assertRaises(ValueError):
                target.targets(self.game,[],selection,[],None)

    def test_only_selected_sources_and_explicit_numeric_values(self):
        out=probe_source.files(self.plan)
        mixins=[k for k in out if "/mixin/" in k]
        self.assertEqual(len(mixins),1)
        one=out[mixins[0]]
        self.assertIn('method="pitch(F)F"',one)
        self.assertIn('private static void',one)
        self.assertIn('ci.getReturnValue()',one)
        self.assertNotIn("tick()",one)
        blind=probe_source.files({**self.plan,"values":[]})
        self.assertNotIn("ci.getReturnValue()",blind[mixins[0]])
        with self.assertRaises(ValueError):probe_source.files({**self.plan,"values":["unknown"]})

    def test_named_and_intermediary_signatures(self):
        mode,points=target.targets(self.game,[],["client"],[],None)
        self.assertEqual((mode,points[0]["name"]),("named","tick"))
        with self.assertRaisesRegex(ValueError,"数值"):
            probe_source.files({**self.plan,"points":points,"values":["client"]})
        game=self.base/"old.jar"
        tiny=self.base/"intermediary-fixture.jar"
        with zipfile.ZipFile(game,"x") as z:
            z.writestr("x.class",table([("a","()V",1)]))
        with zipfile.ZipFile(tiny,"x") as z:
            z.writestr("mappings/mappings.tiny","v1\tofficial\tintermediary\nCLASS\tx\tnet/minecraft/class_310\nMETHOD\tx\t()V\ta\tmethod_1574\n")
        mode,points=target.targets(game,[tiny],["client"],[],None)
        self.assertEqual((mode,points[0]["owner"],points[0]["name"]),("intermediary","net.minecraft.class_310","method_1574"))

    def test_init_leaves_existing_project_alone(self):
        custom=self.base/"manual.txt"
        custom.write_text("mine")
        args=SimpleNamespace(instance=None,jdk=None,signals="",hook=[],target=None,value=[],action="init",project=self.base)
        plan={**self.plan,"instance":str(self.base/"donor/versions/source"),"namespace":"named"}
        with patch.object(target,"environment",return_value=(plan,"cp")),self.assertRaises(ValueError):
            probe.init(args)
        self.assertEqual(custom.read_text(),"mine")

    def test_failed_compile_once_until_inputs_change(self):
        project=self.base/"project"
        for f,content in {"src/Point.java":"bad","resources/fabric.mod.json":"{}"}.items():
            p=project/f
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(content)
        jdk=self.base/"jdk"
        (jdk/"bin").mkdir(parents=True)
        (jdk/"release").write_text("test")
        (jdk/"bin/javac.exe").write_text("fake compiler")
        error=SimpleNamespace(returncode=1,stderr=b"source error",stdout=b"")
        def run():
            probe_build.compile_local(project,jdk,21,"test",{"x":1})
        with patch.object(probe_build.subprocess,"run",return_value=error) as invoke:
            with self.assertRaisesRegex(ValueError,"source error"):run()
            with self.assertRaisesRegex(ValueError,"未重复"):run()
            self.assertEqual(invoke.call_count,1)
            (project/"src/Point.java").write_text("changed")
            with self.assertRaisesRegex(ValueError,"source error"):run()
            self.assertEqual(invoke.call_count,2)

    def test_missing_is_not_zero_and_incomplete_lines(self):
        r=probe.summarize(self.path,["server"])
        self.assertFalse(r["verified"])
        self.assertEqual(r["signals"],{})
        self.path.write_bytes((self.header+"1,100,200,3000,client,2,,0\n2,101,").encode())
        r=probe.summarize(self.path,["client","server"])
        self.assertEqual(r["missing"],["server"])
        self.assertEqual(r["invalid"],0)
        self.assertFalse(r["verified"])

    def test_measurement_and_limits(self):
        rows="1,100,23,3000000,axis,2,0.5,0\n2,101,52,1000000,axis,2,-0.25,0\n"
        self.path.write_bytes((self.header+rows+"#closed,0\n").encode())
        r=probe.summarize(self.path,["axis"])
        self.assertTrue(r["verified"])
        self.assertEqual(r["signals"]["axis"]["values"]["min"],-.25)
        self.assertEqual(r["signals"]["axis"]["p95_ms"],3.0)
        self.assertEqual(probe.summarize(self.path,["axis"],101)["signals"]["axis"]["n"],1)
        for bad in ("#capped,0\n","#closed,1\n","4,102,90,800,axis,2,1,0\n","not-a-row\n"):
            self.path.write_bytes((self.header+rows+bad).encode())
            self.assertFalse(probe.summarize(self.path,["axis"])["verified"])
