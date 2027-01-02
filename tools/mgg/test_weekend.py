"""Offline regression tests for weekend and event gates."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import circle_weekly as cw
import event_tasks as event
from circle_tasks import Row, WEEK, DRAW, TRADE
from free_ten import JST
from progress import Progress, STEPS
from runner import Stop


class WeekendTests(TestCase):
    def test_weekend_only(self):
        start = datetime(2027, 1, 1, 7, tzinfo=JST)
        for offset in range(7):
            steps = cw.daily_steps(STEPS, start+timedelta(days=offset))
            self.assertEqual("circle_weekly" in steps, offset in (1, 2))
            self.assertIn("circle", steps)

    def test_weekly_rows(self):
        for kind, title in ((DRAW, "サークルガチャを10回引く"),
                            (TRADE, "サークル交換所でアイテムを10回購入する")):
            self.assertEqual(Row(title, "6/10", "挑戦").counts(kind), (6, 10))
            with self.assertRaises(Stop):
                Row(title, "6/1", "挑戦").counts(kind)

    def test_clear_does_not_spend(self):
        r = Mock()
        r.progress.effect = r.progress.pending = None
        with patch.object(cw, "stable_page", return_value=(None, ((), 0, 0, True))):
            cw.complete(r)
        r.send.assert_not_called()
        r.claim.assert_not_called()
        r.progress.record.assert_called_once_with("circle_weekly", {"cleared": True})
        r.home.assert_called_with(WEEK)

    def test_weekly_drills_limited_to_gap_and_verified(self):
        r = Mock()
        r.exercise.return_value = 2
        row = Row("戦術演習に5回挑戦する", "5/5", "受取")
        with patch.object(cw, "stable_page", return_value=(None, ((row,), 0, 1, True))):
            self.assertEqual(cw.exercise(r, 3, 5), 2)
        r.exercise.assert_called_once_with(2)
        with patch.object(cw, "stable_page", return_value=(None, ((), 0, 0, True))):
            with self.assertRaises(Stop):
                cw.exercise(r, 3, 5)

    def test_balance_changed_after_restart(self):
        with TemporaryDirectory() as folder:
            r = Mock()
            r.progress = Progress(folder)
            r.progress.start(["circle_weekly"])
            r.progress.record("trade:6", 20)
            r.progress.mark("trade", "trade:6", "previous")
            with patch.object(cw.shop, "balance", return_value=(15, None)), \
                    patch.object(cw.shop, "trade") as trade, self.assertRaises(Stop):
                cw.spend(r, Mock(), TRADE, "trade:6")
            trade.assert_not_called()
            r.reconcile.assert_not_called()


class EventTests(TestCase):
    def test_unlock_and_expiry(self):
        now = datetime(2027, 1, 2, 7, tzinfo=JST)
        with TemporaryDirectory() as folder:
            path = Path(folder)/"event_state.json"
            data = event.load(path)
            self.assertTrue(event.due(data, now))
            data.update(batch_clear=True, unlocks={"second": "2027-01-05",
                                                   "challenge": event.unlock("2027/01/03開催予定")})
            event.save(data, path, now)
            data = event.load(path)
            self.assertEqual(data["next_unlock"], "2027-01-03")
            self.assertFalse(event.due(data, now+timedelta(hours=20, minutes=59)))
            self.assertTrue(event.due(data, now+timedelta(hours=21)))
            event.save(data, path, now+timedelta(days=1))
            self.assertEqual(event.load(path)["next_unlock"], "2027-01-05")
            self.assertFalse(event.due(data, event.END))
            self.assertIsNone(event.unlock("2027/01/12 03:59まで"))

    def test_maze_gates(self):
        row = dict(title="イベント期間中にメイズ探索を10回行う", progress="8/10", button="挑戦")
        self.assertEqual(event.maze_count(row), (8, 10))
        self.assertIsNone(event.maze_count(dict(row, progress="8/20")))
        self.assertIsNone(event.maze_count(dict(row, button="受取")))
        self.assertIsNone(event.maze_count(dict(row, progress="10/10")))

    def test_completed_batch_does_not_open_game_panel(self):
        r = Mock()
        r.progress.pending = None
        with patch.object(event, "load", return_value={"batch_clear": True}), \
             patch.object(event, "open_tasks") as open_tasks:
            event.complete(r)
        open_tasks.assert_not_called()

    @patch.object(event.time, "sleep")
    def test_claim_all_tiers(self, sleep):
        r = Mock()
        r.wait.side_effect = [(event.PANEL+" claim", None), (event.story.REWARD, None),
                              (event.story.REWARD, None)] * 2 + [(event.PANEL+" claimed", "end")]
        self.assertEqual(event.collect(r), "end")
        self.assertEqual(r.send.call_count, 4)

    def test_locked_missions_and_login_defer_until_next_game_day(self):
        now = datetime(2027, 1, 2, 23, tzinfo=JST)
        data = dict(unlocks={"hard1": "2027-01-03", "challenge": "2027-01-03",
                             "second": "2027-01-05"})
        tasks = [dict(title=title) for title in ("イベント HARD1-1", "イベントチャレンジ",
                                                "イベント期間中にゲームに3日ログインする")]
        with patch.object(event, "save"):
            event.summarize(data, tasks, now)
            self.assertTrue(data["batch_clear"])
            self.assertFalse(data["all_clear"])
            self.assertEqual(data["unlocks"]["login"], "2027-01-03")
            event.summarize(data, tasks, now + timedelta(days=1))
            self.assertFalse(data["batch_clear"])
            event.summarize(data, [dict(title="不明")], now)
            self.assertFalse(data["batch_clear"])

    def test_finished_map_cannot_repeat(self):
        r = Mock()
        tasks = [dict(title="イベント NORMAL1-3をクリア", progress="2/3", button="挑戦")]
        self.assertFalse(event.advance(r, {"completed": ["NORMAL1"]}, tasks))
        r.send.assert_not_called()

    def test_maze_ocr_variant_still_checks_counter(self):
        v = Mock()
        v.read.side_effect = ["イペント期間中にメイズ探索を20回行う", "19/20", "挑戦"]
        self.assertEqual(event.maze_count(event.read_task(v, None, 356)), (19, 20))

    def test_future_hard_stage_is_skipped(self):
        r = Mock()
        data = dict(completed=[], unlocks={"hard1": "9999-01-01"})
        row = dict(title="HARD1-1をクリア", progress="0/1", button="挑戦")
        self.assertFalse(event.advance(r, data, [row]))
        r.send.assert_not_called()
