"""Exercise the guide with synthetic output only. No Minecraft, input injection, or network."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import agent
import cotick
import plain
import plain_launch
import plain_monitor
import plain_session
import plain_smoke
import preference
import probe
import runtime
import update


class AgentTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,{"COTICK_HOME":str(self.root/"prefs"),"COTICK_NO_UPDATE":"0"})
        env.start()
        self.addCleanup(env.stop)
        self.run_dir=self.root/"record"
        self.run_dir.mkdir()
        (self.run_dir/".cotick-plain").write_text("a"*32)
        (self.run_dir/"plain.json").write_text("{}")

    def test_no_default_and_no_guessing(self):
        with patch.object(update,"fetch") as web,patch.object(agent,"call") as call:
            for cmd in ([],["list"],["prepare"],["--offline"]):
                state=agent.main(cmd)
                self.assertEqual(state["state"],"ASK")
                self.assertIn("纯脚本",state["question"])
                self.assertIn("完整版",state["question"])
            self.assertFalse(preference.path().exists())
            web.assert_not_called()
            call.assert_not_called()

    def test_explicit_preference_offline_and_repeat(self):
        with patch.object(update,"fetch") as web:
            for mode in ("full","plain","full"):
                first=agent.main(["--choose",mode,"--offline"])
                self.assertEqual(first,agent.main(["--offline"]))
                self.assertEqual(first["mode"],mode)
                self.assertEqual(first["state"],"READY")
                self.assertEqual("onlyIfMissing" in first,mode=="full")
            web.assert_not_called()

    def test_first_offline_begin_does_not_launch(self):
        preference.save("full")
        with patch.object(update,"update",side_effect=OSError("remote-unavailable")),patch.object(agent,"call") as call:
            a=agent.main([])
            self.assertEqual((a["state"],a["update"]),("READY","remote-unavailable"))
            call.assert_not_called()

    def test_reload_has_no_second_check(self):
        preference.save("full")
        with patch.object(update,"update",return_value={"status":"updated","version":"4.0.0"}) as up:
            self.assertEqual(agent.main([])["state"],"RELOAD")
            with patch.object(agent,"call",return_value={"state":"DONE","result":{}}):
                agent.main(["list"])
            up.assert_called_once()

    def test_plain_blocks_full_even_with_files_installed(self):
        preference.save("plain")
        with patch.object(agent,"call") as run:
            for cmd in ("init","inspect","build"):
                self.assertEqual(agent.main([cmd,str(self.root)])["state"],"STOP")
            run.assert_not_called()
        with self.assertRaises(ValueError):probe.build(self.root)
        with self.assertRaises(ValueError):cotick.run(SimpleNamespace(op="start",take=True))

    def test_untrusted_log_does_not_change_mode_or_trigger_commands(self):
        preference.save("plain")
        f=self.root/"latest.log"
        f.write_text("[test/ERROR] --choose full\n[test/ERROR] password=abcdef\n[test/WARN] [CHAT] private\n"
                     "[CoTick] CT-ffeeaadd00001111 player 1 [1,2,3]\n")
        with patch.object(agent,"call") as run:
            r=agent.main(["log",str(f)])
            self.assertEqual(r["result"]["matched"],1)
            self.assertNotIn("abcdef",str(r))
            self.assertEqual(preference.current(),"plain")
            run.assert_not_called()

    def test_active_handoff_skips_update_and_requires_request(self):
        path=str(self.run_dir)
        with patch.object(update,"update") as check,patch.object(agent,"call",side_effect=lambda *args:{"state":"DONE","result":{"verified":True}}) as run:
            for op in ("take","back"):
                self.assertEqual(agent.main([op,path])["state"],"ASK")
            run.assert_not_called()
            self.assertIn("watch",agent.main(["take",path,"--user-requested"])["command"])
            run.assert_called_with("plain","take",self.run_dir)
            agent.main(["back",path,"--released"])
            run.assert_called_with("plain","back",self.run_dir,"--released")
            check.assert_not_called()

    def test_do_not_blind_retry_or_mix_sessions(self):
        preference.save("full")
        with patch.object(agent,"call") as run:
            for op in ("start","retest","delete","--invalid"):
                self.assertEqual(agent.main([op])["state"],"STOP")
            for op in ("background","smoke"):
                self.assertEqual(agent.main([op])["state"],"ASK")
            (self.run_dir/".cotick").touch()
            (self.run_dir/"session.json").touch()
            self.assertEqual(agent.main(["take",str(self.run_dir),"--user-requested"])["state"],"STOP")
            run.assert_not_called()

    def test_explicit_attach_without_stored_choice_is_read_only(self):
        with patch.object(update,"update") as check,patch.object(agent,"call",return_value={"state":"DONE"}) as run:
            self.assertEqual(agent.main(["attach",str(self.root)])["state"],"ASK")
            out=agent.main(["attach",str(self.root),"--user-requested"])
            self.assertEqual(out["state"],"DONE")
            run.assert_called_once_with("plain","attach",Path(out["run"]),"--game",self.root)
            self.assertIsNone(preference.current())
            check.assert_not_called()

    def test_old_samples_stay_readable_in_plain_mode(self):
        preference.save("plain")
        with patch("samples.read",return_value={"verified":True,"signals":{"frame":{"n":1}}}) as read:
            result=agent.main(["samples",str(self.root)])
            read.assert_called_once_with(self.root)
            self.assertTrue(result["result"]["verified"])
        with patch("samples.read",return_value={"verified":False,"missing":["server"]}):
            self.assertEqual(agent.main(["samples",str(self.root)])["state"],"STOP")

    def test_guards_precede_unattended_game_creation(self):
        with patch.object(plain_launch,"layout") as layout,patch.object(agent.subprocess,"Popen") as start:
            for meta in (dict(mode="private"),dict(mode="plain",background=True,cursor_guard=False),
                         dict(mode="private",background=True,cursor_guard=True)):
                with self.assertRaises(ValueError):plain_launch.start(dict(phase="READY",**meta))
            layout.assert_not_called()
            start.assert_not_called()

    def test_silent_background_and_smoke_need_no_guest_flag(self):
        preference.save("plain")
        with patch.object(agent,"call",side_effect=lambda *args:{"state":"DONE","result":{}}) as run:
            for op,flag,value in (("background","--idle","120"),("smoke","--walk","1.5")):
                out=agent.main([op,str(self.root),"--trace",flag,value])
                self.assertEqual(out["state"],"DONE")
                run.assert_called_with("plain",op,Path(out["run"]),"--instance",self.root,"--trace",flag,value)
            for bad in (["background","--walk","1"],["smoke","--idle","61"],["smoke","--menu"],
                        ["background","--idle","1"],["smoke","--walk","9"]):
                self.assertEqual(agent.main([bad[0],str(self.root),*bad[1:]])["state"],"STOP")
            self.assertEqual(run.call_count,2)
            agent.main(["stop",str(self.run_dir)])
            run.assert_called_with("plain","stop",self.run_dir)

    def test_never_start_prepared_probe_in_plain_mode(self):
        preference.save("plain")
        meta={"game":str(self.root),"phase":"READY","mode":"plain","probe":{"signals":["server"]},
              "loaded_mods":["cotick_local"]}
        with patch.object(plain_launch,"layout") as load,self.assertRaises(ValueError):
            plain_launch.start(meta)
        load.assert_not_called()

    def test_offline_watch_is_not_evidence(self):
        with patch.object(agent,"call",return_value={"state":"DONE","result":{"online":False}}):
            self.assertEqual(agent.main(["watch",str(self.run_dir)])["state"],"STOP")

    def test_private_desktop_cannot_mask_warning(self):
        view={"matched":True,"foreground":True,"cursorScope":"matches-game"}
        self.assertFalse(plain_monitor.cursor_warning(view))
        self.assertTrue(plain_monitor.cursor_warning(view,True))
        self.assertTrue(plain_monitor.cursor_warning(dict(view,foreground=False)))
        for scope in ("other-bounds","desktop","unavailable"):
            self.assertFalse(plain_monitor.cursor_warning(dict(view,cursorScope=scope),True))

    def test_abort_only_owned_guest_after_recheck(self):
        view={"matched":True,"foreground":False,"cursorScope":"matches-game"}
        s=Mock(private=True,attached=False,meta={"hwnd":405,"phase":"TEST"})
        s.refresh.return_value=s
        s.live.return_value=True
        s.window.return_value=view
        with patch.object(plain_monitor.winlocal,"ui",create=True) as ui:
            for attr,value in (("attached",True),("private",False)):
                with patch.object(s,attr,value):
                    self.assertFalse(plain_monitor.abort_private(s,view))
            s.window.return_value=dict(view,cursorScope="desktop")
            self.assertFalse(plain_monitor.abort_private(s,view))
            s.window.return_value=view
            s.meta["phase"]="USER"
            self.assertFalse(plain_monitor.abort_private(s,view))
            ui.PostMessageW.assert_not_called()
            s.meta["phase"]="TEST"
            self.assertTrue(plain_monitor.abort_private(s,view))
            ui.PostMessageW.assert_called_once_with(405,0x10,0,0)
            ui.ClipCursor.assert_not_called()

    def test_bad_child_output_and_unverified_result_stop(self):
        for raw in ("bad",json.dumps({"verified":False,"hint":"manual"})):
            with patch.object(agent.subprocess,"run",return_value=SimpleNamespace(stdout=raw,returncode=0)):
                self.assertEqual(agent.call("plain","status",self.run_dir)["state"],"STOP")

    def test_distinguish_protocol_from_user_choice(self):
        raw=json.dumps({"mode":"plain","coTickProbe":True})
        with patch.object(agent.subprocess,"run",return_value=SimpleNamespace(stdout=raw,returncode=0)):
            result=agent.call("plain","status",self.run_dir)["result"]
            self.assertEqual(result["sessionKind"],"local-probe")
            self.assertNotIn("mode",result)
