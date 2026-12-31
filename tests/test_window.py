"""Background invariants without Windows input, downloads, games or native libraries."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock
import zipfile

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import plain_launch as launch
from plain_session import Plain,init
import quiet
import winlocal
import window_guard as guard


class WindowTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.root=self.home/"record"
        self.game=self.root/"game"
        self.game.mkdir(parents=True)
        for name in ("temp","home","logs"):(self.game/name).mkdir()

    def session(self):
        s=init(self.root,{"game":str(self.game),"background":True,"cursor_guard":True,
                          "idle":900,"scene":"flat","mouse_binding":{"policy":"live"}})
        s.save(phase="OBSERVE",pid=555,created=444,hwnd=789)
        return s

    def test_unknown_binding_does_not_start_or_overwrite_original(self):
        with self.assertRaises(ValueError):guard.Binding(b"not a vetted binding")
        self.session()
        lib=self.home/"lwjgl-glfw-9.jar"
        with zipfile.ZipFile(lib,"w") as z:z.writestr(guard.MEMBER,b"unknown")
        original=lib.read_bytes()
        with self.assertRaisesRegex(ValueError,"未验证"):
            guard.protected_binding(self.game,str(lib))
        self.assertEqual(lib.read_bytes(),original)
        self.assertFalse(list((self.game/"temp").rglob("*.jar")))

    def test_binding_refuses_unmarked_directory_or_ambiguous_libraries(self):
        with self.assertRaisesRegex(ValueError,"专用新实例"):guard.protected_binding(self.game,"")
        libs=[]
        for count in range(2):
            p=self.home/f"lwjgl-glfw-{count}.jar"
            with zipfile.ZipFile(p,"x") as z:z.writestr(guard.MEMBER,b"untrusted")
            libs.append(str(p))
        with self.assertRaisesRegex(ValueError,"唯一"):guard.library(os.pathsep.join(libs))
        self.session()
        with self.assertRaisesRegex(ValueError,"第二份"):
            guard.protected_binding(self.game,libs[0],[Path(libs[1])])

    def test_audit_requires_evidence_and_reports_every_failure(self):
        a=guard.DesktopAudit()
        self.assertFalse(a.report()["clear"])
        states=[{"cursorScope":s} for s in ("desktop","desktop","other-bounds","unavailable","desktop")]
        with patch.object(winlocal,"cursor_info",side_effect=states):
            a.sample()
            self.assertFalse(a.report()["clear"])
            a.sample()
            self.assertTrue(a.report()["clear"])
            for _ in range(3):a.sample()
        self.assertFalse(a.report()["clear"])
        self.assertEqual((a.count,a.restricted,a.unavailable),(5,1,1))

    def test_launch_never_falls_back_to_normal_jvm(self):
        s=self.session()
        quiet.write(self.game,["version:4903"])
        s.save(phase="READY",loaded_mods=[],source="stub",java="stub",inputs=[],packs=[],
               options_hash=launch.runtime.sha(self.game/"options.txt"))
        with patch.object(launch,"layout",return_value=({"java":"stub"},"bad")), \
             patch.object(guard,"protected_binding",side_effect=ValueError("missing guard")) as bind, \
             patch.object(launch.subprocess,"Popen") as spawn:
            with self.assertRaisesRegex(ValueError,"missing guard"):launch.start(s.meta)
            bind.assert_called_once_with(self.game,"bad",[],"stub")
            spawn.assert_not_called()

    def test_handoff_cannot_grant_to_non_input_desktop(self):
        s=self.session()
        with patch.object(winlocal,"live",return_value=True),patch.object(winlocal,"ui",create=True) as ui, \
             patch.object(winlocal,"on_input_desktop",return_value=False), \
             patch.object(Plain,"window",return_value={"matched":True,"visible":False}):
            with self.assertRaisesRegex(ValueError,"输入桌面"):s.take()
            ui.ShowWindowAsync.assert_not_called()
            ui.SetForegroundWindow.assert_not_called()
            self.assertEqual(s.refresh().meta["phase"],"OBSERVE")
            self.assertFalse(list(s.game.glob(".cotick-user-*")))

    def test_same_session_hidden_and_revealed_only_after_grant(self):
        s=self.session()
        marker=s.game/(".cotick-user-"+s.token)
        view=dict(matched=True,visible=False,minimized=False,foreground=False,cursorScope="desktop")
        def show(how,flag):
            self.assertEqual(how,s.meta["hwnd"])
            self.assertEqual(marker.exists(),flag==5)
            view.update(visible=flag==5,foreground=False)
        api=Mock()
        api.ShowWindowAsync.side_effect=show
        api.SetForegroundWindow.side_effect=lambda h:view.update(foreground=True)
        with patch.object(winlocal,"live",return_value=True),patch.object(winlocal,"ui",api,create=True), \
             patch.object(winlocal,"on_input_desktop",return_value=True),patch("plain_session.time.sleep"), \
             patch.object(Plain,"observer",return_value={"online":True}),patch.object(Plain,"window",return_value=view):
            with self.assertRaises(ValueError):s.grant(True)
            self.assertTrue(s.take()["verified"])
            self.assertTrue(marker.is_file())
            self.assertIsNone(s.meta["background_since"])
            self.assertEqual(s.refresh().meta["phase"],"USER")
            with self.assertRaises(ValueError):s.stop()
            with self.assertRaises(ValueError):s.back(False)
            view.update(foreground=False)
            self.assertEqual(s.status()["phase"],"USER")
            self.assertTrue(s.back(True)["verified"])
            self.assertFalse(marker.exists())
            self.assertFalse(view["visible"])
            self.assertEqual(s.meta["phase"],"OBSERVE")
            self.assertIsInstance(s.meta["background_since"],int)
            self.assertEqual(s.meta["pid"],555)
            api.SetForegroundWindow.assert_called_once_with(789)

    def test_audio_session_guard_is_best_effort(self):
        self.assertIsInstance(quiet.mute_process(os.getpid()), int)

    def test_silent_settings_only_in_new_test_game(self):
        before=dict(os.environ)
        quiet.write(self.game,["version:4903"])
        self.assertTrue(quiet.configured(self.game))
        env=quiet.environment(self.game)
        self.assertEqual(env["ALSOFT_DRIVERS"],"null")
        self.assertTrue(Path(env["ALSOFT_CONF"]).is_relative_to(self.game))
        self.assertIn("drivers=null",Path(env["ALSOFT_CONF"]).read_text())
        self.assertEqual(before,dict(os.environ))
        with self.assertRaises(FileExistsError):quiet.write(self.game,["version:4903"])
        self.assertTrue(quiet.configured(self.game))
        self.assertEqual(quiet.status(self.game)["openal"],"unconfirmed")
        self.assertFalse(quiet.status(self.game,{"audio-other":1,"audio-null":2})["verified"])

    def test_narrator_and_onboarding_are_separate_from_volume(self):
        quiet.write(self.game,["version:3955"])
        p=self.game/"options.txt"
        text=p.read_text(encoding="utf8")
        for key in ("narrator:0","onboardAccessibility:false","narratorHotkey:false","soundCategory_master:0.0"):
            self.assertIn(key+"\n",text)
            p.write_text(text.replace(key+"\n",""),encoding="utf8")
            with self.assertRaises(ValueError):quiet.environment(self.game)
        p.write_text(text+"narrator:3\n",encoding="utf8")
        with self.assertRaises(ValueError):quiet.environment(self.game)
        self.assertFalse((self.game/"temp/cotick-alsoft.ini").exists())

    def test_sound_backend_requires_a_real_log_line(self):
        quiet.write(self.game,["version:4903"])
        path=self.game/"logs/latest.log"
        prefix="[12:05:12] [Render thread/INFO]: OpenAL initialized on device "
        self.assertIsNone(quiet.device(("[CHAT] "+prefix+"No Output").encode()))
        path.write_text("[Render thread/INFO]: [CHAT] OpenAL initialized on device No Output\n")
        self.assertFalse(quiet.status(self.game)["verified"])
        for driver in ("No Output","OpenAL Soft on No Output"):
            path.write_text(prefix+driver+"\n")
            self.assertTrue(quiet.status(self.game)["verified"])
        path.write_text(prefix+"Private headset\n"+prefix+"No Output\n")
        state=quiet.status(self.game)
        self.assertFalse(state["verified"])
        self.assertEqual(state["openal"],"other")
        self.assertNotIn("headset",str(state))
