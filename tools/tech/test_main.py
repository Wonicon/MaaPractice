"""Tech CLI regression tests. All process, input and window calls are mocked."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import lifecycle
import main
from lifecycle import Binding
from progress import Progress


class TechMainTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.old = Binding(10, 12, Path("tech.exe"), "old")
        self.new = Binding(20, 22, self.old.path, "new")
        self.enterContext(patch.object(main, "OUT", self.folder))
        for name in ("check_cancel", "evidence", "log", "unique", "restart", "connect",
                     "Device", "Daily", "gui", "win32api", "win32event"):
            self.enterContext(patch.object(main, name))
        self.enterContext(patch.object(main.time, "sleep"))
        main.unique.return_value = main.connect.return_value = self.old
        main.restart.return_value = self.new
        main.gui.IsIconic.return_value = False
        main.win32api.GetLastError.return_value = 0
        self.r = main.Daily.return_value

    def progress(self):
        return Progress(self.folder, steps=main.STEPS)

    def pending(self):
        p = self.progress()
        p.start(["stone", "mission"])
        p.mark("stone confirm", "free", self.old.created)
        return p

    def test_default_align_has_no_tasks_or_progress_writes(self):
        main.main([])
        main.Device.assert_called_once_with(False, game=main.TECH, folder=self.folder)
        main.Device.return_value.align.assert_called_once_with(startup=False)
        main.Daily.assert_not_called()
        self.assertFalse(self.progress().path.exists())

    def test_launch_daily_and_confirm_home_after_each_step(self):
        main.unique.return_value = None
        main.main(["daily", "--launch"])
        main.unique.assert_called_once_with(main.TECH)
        main.connect.assert_called_once_with(main.TECH, launch=True)
        main.Device.assert_called_once_with(target=self.old, game=main.TECH, folder=self.folder)
        main.Device.return_value.align.assert_called_once_with(startup=True)
        calls = []
        for i, step in enumerate(main.STEPS):
            calls.append(call.lobby(startup=i == 0))
            if step != "login":
                calls.append(getattr(call, step)())
            calls.append(call.wait("home"))
        self.assertEqual(self.r.method_calls, calls)
        self.assertEqual([s["step"] for s in self.progress().data["completed"]], list(main.STEPS))

    def test_dmm_launch_uses_the_tech_uri_exactly_once(self):
        main.unique.return_value = None
        with patch.object(main, "connect", lifecycle.connect), \
             patch.object(lifecycle, "check_cancel"), \
             patch.object(lifecycle, "unique", side_effect=[None, None, self.new]), \
             patch.object(lifecycle, "already_running", return_value=False), \
             patch.object(lifecycle.os, "startfile") as launch:
            main.main(["login", "--launch"])
        launch.assert_called_once_with("dmmgameplayer://play/ACL/techcronossx_cl/cl/win")
        main.Device.assert_called_once_with(target=self.new, game=main.TECH, folder=self.folder)

    def test_waits_for_existing_process_without_duplicate_launch(self):
        main.unique.return_value = None
        with patch.object(main, "connect", lifecycle.connect), \
             patch.object(lifecycle, "check_cancel"), \
             patch.object(lifecycle, "unique", side_effect=[None, self.new]), \
             patch.object(lifecycle, "already_running", return_value=True) as running, \
             patch.object(lifecycle.os, "startfile") as launch:
            main.main(["login", "--launch"])
        running.assert_called_once_with(main.TECH)
        launch.assert_not_called()

    def test_empty_resume_does_not_launch(self):
        main.main(["resume"])
        main.unique.assert_not_called()
        main.connect.assert_not_called()
        main.Device.assert_not_called()

    def test_manual_restart_with_empty_queue_returns_to_lobby(self):
        main.main(["restart", "--restarts", "0"])
        main.restart.assert_called_once_with(self.old, main.TECH)
        self.assertEqual(self.r.method_calls, [call.lobby(startup=True)])

    def test_no_launch_or_kill_without_ocr(self):
        with patch.object(main, "OCR", self.folder), self.assertRaisesRegex(main.Stop, "OCR"):
            main.main(["restart"])
        main.unique.assert_not_called()
        main.restart.assert_not_called()

    def test_mutex_blocks_mgg_and_tech_and_closes_on_error(self):
        main.win32api.GetLastError.return_value = 183
        with self.assertRaisesRegex(main.Stop, "MGG"):
            main.main(["daily"])
        main.win32event.CreateMutex.assert_called_once_with(None, False, r"Local\MaaIntegratedMGG")
        main.win32event.CreateMutex.return_value.Close.assert_called_once()
        main.Device.assert_not_called()

    def test_pending_cannot_be_replaced_by_a_new_queue(self):
        p = self.pending()
        before = p.path.read_bytes()
        for step in ("login", "daily", "expedition"):
            with self.assertRaisesRegex(RuntimeError, "resume"):
                main.main([step])
            self.assertEqual(p.path.read_bytes(), before)
        main.Device.assert_not_called()

    def test_same_session_with_zero_budget_cannot_replay_pending(self):
        self.pending()
        with self.assertRaisesRegex(main.Stop, "restart"):
            main.main(["resume", "--restarts", "0"])
        main.Device.assert_not_called()
        main.restart.assert_not_called()
        self.assertEqual(self.progress().effect, "free")

    def test_automatic_resume_consumes_budget_before_pending_reconciliation(self):
        self.pending()
        self.r.stone.side_effect = main.WaitExpired("no receipt")
        with self.assertRaisesRegex(main.Stop, "额度"):
            main.main(["resume"])
        main.restart.assert_called_once_with(self.old, main.TECH)
        main.Device.assert_called_once_with(target=self.new, game=main.TECH, folder=self.folder)
        self.r.stone.assert_called_once()
        self.r.mission.assert_not_called()
        self.assertEqual(self.progress().effect, "free")

    def test_resume_after_external_restart_verifies_before_advancing(self):
        self.pending()
        main.unique.return_value = None
        main.connect.return_value = self.new

        def reconcile():
            p = main.Daily.call_args.args[1]
            self.assertEqual(p.pending["session"], self.old.created)
            p.resolve("free", "verified")

        self.r.stone.side_effect = reconcile
        main.main(["resume", "--restarts", "0"])
        main.connect.assert_called_once_with(main.TECH, launch=True)
        main.restart.assert_not_called()
        self.r.mission.assert_called_once()
        self.assertEqual(self.progress().data["completed"][0]["verified"], {"free": "verified"})

    def test_pending_without_receipt_never_completes(self):
        self.pending()
        main.unique.return_value = self.new
        with self.assertRaisesRegex(main.Stop, "尚未核实"):
            main.main(["resume"])
        self.r.mission.assert_not_called()
        self.assertEqual(self.progress().queue, ["stone", "mission"])

    def test_stall_reenters_only_the_current_task_after_restart(self):
        self.progress().start(["expedition", "reinforce", "raid"])
        self.r.reinforce.side_effect = [main.Stalled("no frames"), None]
        main.main(["resume"])
        main.restart.assert_called_once_with(self.old, main.TECH)
        self.r.expedition.assert_called_once()
        self.assertEqual(self.r.reinforce.call_count, 2)
        self.r.raid.assert_called_once()
        self.assertEqual(self.progress().data["interrupted"]["step"], "reinforce")
        self.assertEqual(self.progress().queue, [])

    def test_restart_budget_is_shared_across_tasks(self):
        self.progress().start(["expedition", "mission"])
        self.r.expedition.side_effect = [main.Stalled("first"), None]
        self.r.mission.side_effect = main.Stalled("second")
        with self.assertRaisesRegex(main.Stop, "额度"):
            main.main(["resume"])
        main.restart.assert_called_once_with(self.old, main.TECH)
        self.assertEqual(self.progress().queue, ["mission"])

    def test_same_process_after_restart_is_not_a_valid_receipt_source(self):
        self.pending()
        main.restart.return_value = self.old
        with self.assertRaisesRegex(main.Stop, "新进程"):
            main.main(["resume"])
        main.Device.assert_not_called()
        self.assertEqual(self.progress().effect, "free")

    def test_late_home_does_not_resubmit_completed_task(self):
        self.r.wait.side_effect = [main.WaitExpired("home"), main.WaitExpired("home"), None]
        main.main(["mission"])
        self.r.mission.assert_called_once()
        main.restart.assert_called_once_with(self.old, main.TECH)
        self.assertEqual(self.progress().queue, [])

    def test_lost_window_relaunch_never_kills_by_pid(self):
        main.unique.side_effect = [self.old, None]
        self.r.lobby.side_effect = [main.LostGame(), None]
        main.main(["login"])
        main.restart.assert_called_once_with(None, main.TECH)
        self.assertEqual(self.r.lobby.call_args_list, [call(startup=False), call(startup=True)])

    def test_replacement_process_cannot_authorize_restart(self):
        main.unique.side_effect = [self.old, self.new]
        self.r.lobby.side_effect = main.LostGame()
        with self.assertRaisesRegex(main.Stop, "替换"):
            main.main(["login"])
        main.restart.assert_not_called()
        self.assertEqual(self.progress().queue, ["login"])

    def test_soft_timeout_then_unknown_screen_does_not_restart(self):
        self.r.lobby.side_effect = [None, main.Stop("未知页面")]
        self.r.raid.side_effect = main.WaitExpired("raid")
        with self.assertRaisesRegex(main.Stop, "未知页面"):
            main.main(["raid"])
        self.r.raid.assert_called_once()
        main.restart.assert_not_called()
        self.assertEqual(self.progress().queue, ["raid"])

    def test_minimized_window_blocks_automatic_restart(self):
        main.gui.IsIconic.return_value = True
        self.r.lobby.side_effect = main.Stalled()
        with self.assertRaisesRegex(main.Stop, "最小化"):
            main.main(["login"])
        main.restart.assert_not_called()

    def test_ocr_or_user_input_failures_stop_without_restart(self):
        for error in (main.Stop("OCR"), RuntimeError("鼠标正在使用"), KeyboardInterrupt()):
            self.r.lobby.side_effect = error
            with self.assertRaises(type(error)):
                main.main(["expedition"])
        main.restart.assert_not_called()
        self.r.expedition.assert_not_called()


if __name__ == "__main__":
    unittest.main()
