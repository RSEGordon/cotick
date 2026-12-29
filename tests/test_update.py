"""Unattended migration, local choices and release channels. Never use a real installation or network."""
from __future__ import annotations
import io
import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch,call
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import update as u
import preference as pref


def index(blobs,rev,mode="full"):
    obj = {"schema":1,"revision":rev,"version":"4.0.0","files":{n:u.digest(b) for n,b in blobs.items()}}
    if mode=="plain":
        obj["edition"]=mode
    return u.encode(obj)


def asset(blobs,raw,mode="full"):
    f=io.BytesIO()
    with zipfile.ZipFile(f,"w") as z:
        for k,b in {**blobs,u.INDEX:raw}.items():
            z.writestr("cotick/"+k,b)
    data=f.getvalue()
    p={"schema":1,"revision":json.loads(raw)["revision"],"version":"4.0.0","mode":mode,
       "size":len(data),"sha256":u.digest(data),"manifest_sha256":u.digest(raw)}
    return u.encode(p),data


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()/"skills/cotick"
        home = self.base.parents[1]/"state"
        env = patch.dict(os.environ,{"COTICK_NO_UPDATE":"0","COTICK_HOME":str(home)})
        env.start()
        self.addCleanup(env.stop)
        pref.save("full")
        self.old={k:b"same" for k in u.CORE}|{"references/past.md":b"retired"}
        self.new={k:b"same" for k in u.CORE}|{"references/new.md":b"new","SKILL.md":b"updated"}
        self.here=index(self.old,1)
        self.there=index(self.new,2)
        self.first=asset(self.old,self.here)
        self.next=asset(self.new,self.there)
        for k,b in {**self.old,u.INDEX:self.here,"local.txt":b"preserve"}.items():
            p=self.base/k
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b)

    def state(self):
        return {p.relative_to(self.base).as_posix():p.read_bytes() for p in self.base.rglob("*") if p.is_file()}

    def test_choice_first_no_network(self):
        with patch.object(u,"fetch") as get:
            for case in (None,b"{",b'{"mode":"plain"}',b'{"schema":1,"mode":"auto"}'):
                pref.reset()
                if case is not None:pref.path().write_bytes(case)
                self.assertEqual(u.update(self.base)["status"],"needs_choice")
            get.assert_not_called()
            self.assertEqual(u.main(["--choose","plain","--offline"])["mode"],"plain")
            self.assertEqual(u.main(["--show"])["mode"],"plain")
            self.assertEqual(json.loads(pref.path().read_bytes()),{"schema":1,"mode":"plain"})
            self.assertEqual(u.main(["--reset"])["status"],"needs_choice")
            get.assert_not_called()

    def test_unchanged_one_request(self):
        before=self.state()
        with patch.object(u,"fetch",return_value=self.first[0]) as get:
            self.assertEqual(u.update(self.base)["status"],"current")
            get.assert_called_once_with(u.REMOTE+"full.json",2048,2.5)
        self.assertEqual(self.state(),before)

    def test_disabled_no_request(self):
        with patch.dict(os.environ,{"COTICK_NO_UPDATE":"1"}),patch.object(u,"fetch") as get:
            self.assertEqual(u.update(self.base)["status"],"skipped")
            get.assert_not_called()

    def test_check_only(self):
        before=self.state()
        with patch.object(u,"fetch",return_value=self.next[0]) as get:
            self.assertEqual(u.update(self.base,True)["status"],"available")
            self.assertEqual(get.call_count,1)
        self.assertEqual(before,self.state())

    def test_download_verify_install(self):
        with patch.object(u,"fetch",side_effect=self.next) as get:
            self.assertEqual(u.update(self.base)["status"],"updated")
            self.assertEqual(get.call_args_list,[
                call(u.REMOTE+"full.json",2048,2.5),
                call(u.ORIGIN+"/releases/download/v4.0.0/CoTick-4.0.0.zip",len(self.next[1]),20)])
        self.assertEqual(self.state(),{**self.new,u.INDEX:self.there,"local.txt":b"preserve"})

    def test_switch_only_requested_channel(self):
        plain={k:v for k,v in self.old.items() if u.script_file(k)}
        raw=index(plain,1,"plain")
        plain_asset=asset(plain,raw,"plain")
        for mode,release in (("plain",plain_asset),("full",self.first)):
            pref.save(mode)
            with patch.object(u,"fetch",side_effect=release) as get:
                self.assertEqual(u.update(self.base)["status"],"updated")
                self.assertEqual(get.call_args_list[0][0][0],u.REMOTE+mode+".json")
                self.assertIn(u.filename("4.0.0",mode),get.call_args_list[1][0][0])
            self.assertEqual((self.base/"scripts/probe.py").exists(),mode=="full")
            self.assertEqual((self.base/"local.txt").read_text(),"preserve")
            self.assertEqual(pref.current(),mode)
            with patch.object(u,"fetch",return_value=release[0]) as get:
                self.assertEqual(u.update(self.base)["status"],"current")
                get.assert_called_once_with(u.REMOTE+mode+".json",2048,2.5)

    def test_mode_mismatch_and_extra_builder_in_plain_zip(self):
        before=self.state()
        pref.save("plain")
        wrong={k:v for k,v in self.new.items() if not k.startswith("bridge/")}
        plain=asset(wrong,index(wrong,2,"plain"),"plain")
        for release in (self.next,plain,asset(self.new,self.there,"plain")):
            with patch.object(u,"fetch",side_effect=release),self.assertRaises(ValueError):
                u.update(self.base)
            self.assertEqual(before,self.state())

    def test_changed_preference_during_download(self):
        before=self.state()
        def download(url,*args):
            if url.endswith("full.json"):return self.next[0]
            pref.save("plain")
            return self.next[1]
        with patch.object(u,"fetch",side_effect=download),self.assertRaisesRegex(ValueError,"mode-changed"):
            u.update(self.base)
        self.assertEqual(before,self.state())

    def test_bad_payload(self):
        for bad in (asset({**self.new,"SKILL.md":b"bad"},self.there),
                    (self.next[0],self.first[1]),asset({**self.new,"notes.txt":b"unmanaged"},self.there)):
            before=self.state()
            with patch.object(u,"fetch",side_effect=bad),self.assertRaises(ValueError):
                u.update(self.base)
            self.assertEqual(before,self.state())

    def test_local_edit_before_and_during_download(self):
        (self.base/"SKILL.md").write_bytes(b"my edits")
        before=self.state()
        with patch.object(u,"fetch",side_effect=self.next) as get,self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual(get.call_count,1)
        self.assertEqual(before,self.state())
        (self.base/"SKILL.md").write_bytes(self.old["SKILL.md"])
        def fetch(url,*args):
            if url.endswith("full.json"):return self.next[0]
            (self.base/"SKILL.md").write_bytes(b"just saved")
            return self.next[1]
        with patch.object(u,"fetch",side_effect=fetch),self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual((self.base/"SKILL.md").read_bytes(),b"just saved")
        self.assertEqual((self.base/u.INDEX).read_bytes(),self.here)

    def test_collision(self):
        (self.base/"references/new.md").write_bytes(b"local notes")
        before=self.state()
        with patch.object(u,"fetch",side_effect=self.next),self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual(before,self.state())

    def test_protected_checkout(self):
        (self.base/".git").mkdir()
        with patch.object(u,"fetch",side_effect=self.next) as get:
            self.assertEqual(u.update(self.base)["reason"],"protected-checkout")
            self.assertEqual(get.call_count,1)

    def test_path_traversal_and_binary(self):
        for k in ("../other.py","scripts/../evil.py","scripts/C:/temp.py","scripts/evil.exe",
                  "docs/unmanaged.md","assets/x.jar","bridge/src/demo.java","scripts/Agent.py"):
            with self.assertRaises(ValueError):
                u.parse(index({**self.old,k:b"wrong"},3))

    def test_redirect_boundary(self):
        h=u.ReleaseRedirect()
        req=u.urllib.request.Request(u.ORIGIN+"/releases/download/v4.0.0/test.zip")
        for other in ("https://example.org/test","http://release-assets.githubusercontent.com/test",
                      "https://release-assets.githubusercontent.com@bad.net/a"):
            with self.assertRaises(OSError):h.redirect_request(req,None,302,"",{},other)

    def test_rollback(self):
        before=self.state()
        real=os.replace
        def locked(src,dst):
            if Path(dst).name==u.INDEX and Path(src).name.startswith("new"):
                raise PermissionError("busy")
            return real(src,dst)
        with patch.object(u,"fetch",side_effect=self.next),patch.object(os,"replace",locked),self.assertRaises(PermissionError):
            u.update(self.base)
        self.assertEqual(before,self.state())

    def test_older_index_does_not_downgrade(self):
        (self.base/u.INDEX).write_bytes(self.there)
        with patch.object(u,"fetch",side_effect=self.first) as get:
            self.assertEqual(u.update(self.base)["status"],"current")
            self.assertEqual(get.call_count,1)
