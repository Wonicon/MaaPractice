"""No desktop input. Test stamp guards with fragments and real recorded pages."""
import unittest
from unittest.mock import Mock, patch

import main
import season
import stamp
import test_season as replay
from tech_runtime import Stop, STEPS


class StampTests(unittest.TestCase):
    def test_not_part_of_daily(self):
        self.assertIn("stamp", main.TASKS)
        self.assertNotIn("stamp", STEPS)
        self.assertIn("event", main.TASKS)

    def test_require_stamp_logo_in_last_slot(self):
        frame = replay.frame()
        frame[239:264, 621:898] = (232, 120, 172)
        frame[166:210, 710:854] = season.template("stamp_banner")
        self.assertIsNotNone(stamp.last_banner(frame))
        frame[239:264, 927:1204] = (232, 120, 172)
        self.assertIsNone(stamp.last_banner(frame))
        frame[384:409, 621:898] = (232, 120, 172)
        frame[311:355, 710:854] = season.template("stamp_banner")
        self.assertIsNotNone(stamp.last_banner(frame))

    def test_stuck_arrow_is_not_retried(self):
        r = Mock()
        r.progress.pending = None
        r.wait.return_value = ("", None)
        with patch.object(stamp.time, "sleep"), patch.object(stamp, "read_page", return_value=(2, 4, False)):
            with self.assertRaisesRegex(Stop, "翻页"):
                stamp.pages(r, "period")
        r.send.assert_called_once()

    def test_reconnect_never_repeats_pending_submission(self):
        r = Mock()
        r.progress.pending = {"effect": "stamp_2"}
        r.progress.effect = "stamp_2"
        r.progress.data = {"observations": {"stamp_2": {"page": 2}}}
        with patch.object(stamp.time, "sleep"), patch.object(stamp, "verify",
                                                            return_value=((2, 4, True), None)):
            with self.assertRaisesRegex(Stop, "未核实"):
                stamp.pages(r, "period")
        r.send.assert_not_called()

    def test_reject_ambiguous_count_or_second_material(self):
        r = Mock()
        a = replay.frame()
        r.read.side_effect = ["以下のアイテムを消費して解放可能なスタンプを全て解放します。", "OK", "80"]
        with self.assertRaises(Stop):
            stamp.material_count(r, a)
        a[270:360, 500:580] = 255
        with self.assertRaises(Stop):
            stamp.material_count(r, a)

    def test_alternate_ok_and_count_crops(self):
        r = Mock()
        r.read.side_effect = ["以下のアイテムを消費して解放可能なスタンプを全て解放します。",
                              "", "OK", "", "", "9"]
        self.assertEqual(stamp.material_count(r, replay.frame()), 9)


@unittest.skipUnless((replay.LOCAL/"st11.png").exists(), "private Stamp Rally screenshots")
class StampPlayback(unittest.TestCase):
    def setUp(self):
        game = replay.EventReplay()
        self.addCleanup(game.doCleanups)
        game.setUp()
        game.p.start(["stamp"])
        self.game = game

    def test_rewards_auto_advance_then_manual_turns(self):
        game = self.game
        game.play([("stNow", (724, 669)), ("menu", (1164, 657)), ("stHome", (759, 328)),
                   ("st2", (1141, 663)), ("st3", (755, 590)), ("st4", (637, 526)),
                   ("st5", (1141, 663)), ("st6", (755, 590)), ("st7", (637, 526)),
                   ("st8", (1234, 340)), ("st10", (1234, 340)),
                   ("st11", (138, 661)), ("stNow", None)])
        game.r.stamp()
        self.assertEqual(game.name, "stNow")
        self.assertIsNone(game.p.pending)
        self.assertEqual([entry["stamps"] for entry in game.p.data["verified"].values()], [13, 2])
        self.assertEqual(game.p.data["observations"]["last_page"], 4)

    def test_dialog_cannot_be_mistaken_for_board(self):
        for name in ("st3", "st6"):
            a = replay.image(name)
            self.assertFalse(self.game.r.has(a, stamp.BOARD))
            self.assertTrue(self.game.r.has(a, stamp.CONFIRM))
        self.assertFalse(self.game.r.has(replay.image("st8"), stamp.BULK))

    @unittest.skipUnless((replay.LOCAL/"stActual.png").exists(), "completed card unavailable")
    def test_completed_first_page_does_not_resubmit(self):
        self.game.play([("stActual", (1234, 340)), ("st8", (1234, 340)),
                        ("st10", (1234, 340)), ("st11", (138, 661)), ("stNow", None)])
        stamp.pages(self.game.r, "2026/12/2111:59")
        self.assertEqual(self.game.name, "stNow")
        self.assertFalse(self.game.p.data["verified"])

    def test_no_previous_period_spend(self):
        self.game.p.record("expiry", "2025/12/3111:59")
        self.game.play([("stNow", (724, 669)), ("menu", (1164, 657)), ("stHome", None)])
        with self.assertRaisesRegex(Stop, "换期"):
            self.game.r.stamp()
        self.assertIsNone(self.game.p.pending)
