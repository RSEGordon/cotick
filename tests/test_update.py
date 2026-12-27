"""Offline tests for the pre-task check. No requests or real installations."""
from __future__ import annotations
import io
import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import update as u


def index(blobs, revision):
    return json.dumps({"schema":1, "revision":revision, "version":"3.0.1",
                       "files":{k:u.digest(v) for k,v in blobs.items()}}).encode()


def archive(blobs, manifest):
    f = io.BytesIO()
    with zipfile.ZipFile(f,"w") as z:
        for k,b in {**blobs,u.INDEX:manifest,"docs/unmanaged.txt":b"ignore"}.items():
            z.writestr("cotick-main/"+k,b)
    return f.getvalue()


class UpdateTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ,{"COTICK_NO_UPDATE":"0"})
        env.start()
        self.addCleanup(env.stop)
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name).resolve()
        self.old = {k:b"same" for k in u.CORE} | {"references/past.md":b"retired"}
        self.new = {k:b"same" for k in u.CORE} | {"references/new.md":b"new", "SKILL.md":b"updated"}
        self.here = index(self.old,1)
        self.there = index(self.new,2)
        self.data = archive(self.new,self.there)
        for k,b in {**self.old,u.INDEX:self.here,"local.txt":b"preserve"}.items():
            p = self.base/k
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b)

    def state(self):
        return {p.relative_to(self.base).as_posix():p.read_bytes() for p in self.base.rglob("*") if p.is_file()}

    def test_unchanged_one_request(self):
        before = self.state()
        with patch.object(u, "fetch", return_value=self.here) as get:
            self.assertEqual(u.update(self.base)["status"], "current")
            get.assert_called_once_with(u.REMOTE,65536,2.5)
        self.assertEqual(self.state(),before)

    def test_disabled_no_request(self):
        with patch.dict(os.environ,{"COTICK_NO_UPDATE":"1"}), patch.object(u,"fetch") as get:
            self.assertEqual(u.update(self.base)["status"], "skipped")
            get.assert_not_called()

    def test_check_only(self):
        before = self.state()
        with patch.object(u,"fetch",return_value=self.there) as get:
            self.assertEqual(u.update(self.base,True)["status"],"available")
            self.assertEqual(get.call_count,1)
        self.assertEqual(before,self.state())

    def test_download_verify_install(self):
        with patch.object(u,"fetch",side_effect=[self.there,self.data]) as get:
            self.assertEqual(u.update(self.base)["status"],"updated")
            self.assertEqual(get.call_count,2)
        self.assertEqual(self.state(),{**self.new,u.INDEX:self.there,"local.txt":b"preserve"})

    def test_bad_payload(self):
        for bad in (archive({**self.new,"SKILL.md":b"bad"},self.there),archive(self.old,self.here)):
            before=self.state()
            with patch.object(u,"fetch",side_effect=[self.there,bad]), self.assertRaises(ValueError):
                u.update(self.base)
            self.assertEqual(before,self.state())

    def test_local_edit(self):
        (self.base/"SKILL.md").write_bytes(b"my edits")
        before=self.state()
        with patch.object(u,"fetch",return_value=self.there) as get, self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual(get.call_count,1)
        self.assertEqual(before,self.state())

    def test_edit_during_download(self):
        def fetch(url,*args):
            if url == u.REMOTE:
                return self.there
            (self.base/"SKILL.md").write_bytes(b"just saved")
            return self.data
        with patch.object(u,"fetch",side_effect=fetch), self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual((self.base/"SKILL.md").read_bytes(),b"just saved")
        self.assertEqual((self.base/u.INDEX).read_bytes(),self.here)

    def test_collision(self):
        (self.base/"references/new.md").write_bytes(b"local notes")
        before=self.state()
        with patch.object(u,"fetch",side_effect=[self.there,self.data]), self.assertRaisesRegex(ValueError,"local-edits"):
            u.update(self.base)
        self.assertEqual(before,self.state())

    def test_path_traversal(self):
        for k in ("../other.py","scripts/../evil.py","scripts/C:/temp.py","scripts/evil.exe","docs/unmanaged.md"):
            with self.assertRaises(ValueError):
                u.parse(index({**self.old,k:b"wrong"},3))

    def test_rollback(self):
        before=self.state()
        real=os.replace
        def locked(src,dst):
            if Path(dst).name == u.INDEX and Path(src).name.startswith("new"):
                raise PermissionError("busy")
            return real(src,dst)
        with patch.object(u,"fetch",side_effect=[self.there,self.data]), patch.object(os,"replace",locked), self.assertRaises(PermissionError):
            u.update(self.base)
        self.assertEqual(before,self.state())

    def test_older_index_does_not_downgrade(self):
        (self.base/u.INDEX).write_bytes(self.there)
        with patch.object(u,"fetch",return_value=self.here) as get:
            self.assertEqual(u.update(self.base)["status"],"current")
            self.assertEqual(get.call_count,1)


if __name__ == "__main__":
    unittest.main()
