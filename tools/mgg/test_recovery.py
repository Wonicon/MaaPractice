"""No process termination or physical mouse input. Run with Python unittest."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

import daily
import free_ten
import simulation
import seven_days
import story
from vision import single_ten_price
import circle_tasks
import circle_shop
import legacy
import lifecycle
import main
import maze
import runner
from progress import Progress


class FreeTenTests(unittest.TestCase):
    def test_expiry(self):
        end = free_ten.END
        self.assertTrue(free_ten.active(end - free_ten.timedelta(seconds=1)))
        self.assertFalse(free_ten.active(end))
        with patch.object(free_ten, "active", return_value=False):
            self.assertEqual(free_ten.daily_steps(("mail", "free_ten", "dig")), ("mail", "dig"))
            r = Mock()
            r.progress.done.return_value = False
            r.progress.pending = None
            free_ten.run(r)
            r.nav.assert_not_called()
            r.send.assert_not_called()

    def test_price_prefix(self):
        frame = np.full((720, 1280, 3), 255, dtype=np.uint8)
        self.assertFalse(single_ten_price(frame))
        frame[590, 1163] = 0
        self.assertTrue(single_ten_price(frame))
        frame[590, 1148] = 0
        self.assertFalse(single_ten_price(frame))

    def test_reject_wrong_date_or_price(self):
        r = Mock()
        r.has.side_effect = lambda a, rule: rule != free_ten.USED
        for date, price, expected in [
                ("2027/01/0903:59まで", "0", "free"),
                ("2027/01/0903:59まで", "3000", "unknown"),
                ("2027/02/0903:59まで", "0", "unknown")]:
            r.v.read.side_effect = [date, price]
            self.assertEqual(free_ten.state(r, None), expected)

    @patch.object(free_ten, "active", return_value=True)
    @patch.object(free_ten.time, "sleep")
    @patch.object(free_ten, "state", return_value="free")
    def test_pending_never_repeats(self, *_):
        r = Mock()
        r.wait.return_value = (free_ten.PAGE, None)
        r.progress.done.return_value = False
        r.progress.effect = free_ten.TAG
        with self.assertRaises(runner.Stop):
            free_ten.run(r)
        r.send.assert_not_called()


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.p = Progress(self.folder)
        for module in (main, runner, daily):
            p = patch.object(module, "log")
            p.start()
            self.addCleanup(p.stop)
        for name in ("main.check_cancel", "main.evidence", "main.time.sleep"):
            p = patch(name)
            p.start()
            self.addCleanup(p.stop)

    def service(self):
        r = daily.Daily.__new__(daily.Daily)
        r.progress = Progress(self.folder)
        r.device = SimpleNamespace(target=SimpleNamespace(created="after"))
        return r

    def test_mining_shortcut_follows_right_hand_timer(self):
        r = self.service()
        r.wait = Mock(return_value=(daily.HOME + " quest_btn", object()))
        r.v = Mock()
        r.nav = Mock()
        for label, x in (("24時間19分", 1183), ("1時間5分", 1183),
                         ("", 975), ("あと2日", 975), ("24時間75分", 975)):
            with self.subTest(label=label):
                r.v.read.return_value = label
                r.open_dig("dig close")
                self.assertEqual(r.nav.call_args.args[1], (x, 526))
                self.assertEqual(r.nav.call_args.args[2], "dig close")

    def test_mining_panel_already_open(self):
        r = self.service()
        r.wait = Mock(return_value=("dig close", object()))
        r.nav = Mock()
        self.assertEqual(r.open_dig("dig close"), r.wait.return_value)
        r.nav.assert_not_called()

    def test_mining_toast_wait_preserves_original_price(self):
        self.p.start(["dig"])
        rule = "dig close quick_button"
        for changed in (False, True):
            r = self.service()
            ref = np.zeros((720, 1280, 3), np.uint8)
            fresh = ref.copy()
            if changed:
                fresh[549:579, 640:858] = 255
            covered = object()
            r.device.capture = Mock(return_value=covered)
            r.has = lambda a, key: (key == "close quick_button" if a is covered else key == rule)
            r.wait = Mock(return_value=(rule, fresh))
            r._send_once = Mock(side_effect=[runner.Unsent("toast"), None])
            if changed:
                with self.assertRaises(runner.Unsent):
                    r.send(rule, ref, (808, 566), extra=[(640, 549, 218, 30)])
            else:
                r.send(rule, ref, (808, 566), extra=[(640, 549, 218, 30)])
            r.wait.assert_called_once_with(rule, timeout=8)
            self.assertEqual(r._send_once.call_count, 1 if changed else 2)

    def test_quick_uses_price_without_reading_attempts(self):
        for price, prefix, allowed in (("0", 100, True), ("0", 250, False),
                                       ("50", 100, False), ("", 100, False)):
            with self.subTest(price=price, prefix=prefix):
                self.p.start(["dig"])
                r = self.service()
                frame = np.full((720, 1280, 3), prefix, np.uint8)
                r.wait = Mock(return_value=("dig close", frame))
                r.v = Mock()
                r.v.read.return_value = price
                r.send = Mock()
                r.confirm_quick = Mock()
                r.free_quick()
                r.v.read.assert_called_once_with(frame, (722,550,28,29), line=True)
                self.assertEqual(r.send.called, allowed)
                self.assertEqual(r.confirm_quick.called, allowed)

    def test_pending_quick_does_not_resubmit(self):
        self.p.start(["dig"])
        self.p.mark("quick_prompt quick_submit", "free_quick", "before")
        r = self.service()
        r.wait = Mock(return_value=("dig close", np.zeros((720, 1280, 3), np.uint8)))
        r.v = Mock()
        r.v.read.return_value = "0"
        r.send = Mock()
        with self.assertRaises(runner.Stop):
            r.free_quick()
        r.send.assert_not_called()
        self.assertEqual(r.progress.effect, "free_quick")

    def test_quick_checks_both_balances_without_a_counter(self):
        for paid in ("1,550", "1,500", ""):
            r = self.service()
            r.wait = Mock(side_effect=[("quick_prompt quick_submit", None), (daily.REWARD, None)])
            r.v = Mock()
            r.v.read.side_effect = ["14,150", "14,150", "1,550", paid]
            r.send, r.ack, r.nav = Mock(), Mock(), Mock()
            if paid == "1,550":
                r.confirm_quick()
                self.assertEqual(r.send.call_args.args[0], "quick_prompt quick_submit")
                r.ack.assert_called_once_with("free_quick")
            else:
                with self.assertRaises(runner.Stop):
                    r.confirm_quick()
                r.send.assert_not_called()

    def test_quick_compact_balance_and_isolated_zeros(self):
        for extra_digit in (False, True):
            frame = np.full((720, 1280, 3), 255, np.uint8)
            for x in (590, 875):
                frame[258:278, x-7:x+7] = 50
            if extra_digit:
                frame[258:278, 842:853] = 50
            r = self.service()
            r.wait = Mock(side_effect=[("quick_prompt quick_submit", frame), (daily.REWARD, None)])
            r.v = Mock()
            r.v.read.side_effect = ["184K", "184K", "", "", "0", "0"]
            r.send, r.ack, r.nav = Mock(), Mock(), Mock()
            if extra_digit:
                with self.assertRaises(runner.Stop):
                    r.confirm_quick()
                r.send.assert_not_called()
            else:
                r.confirm_quick()
                r.ack.assert_called_once_with("free_quick")

    def test_login_bonuses_and_delayed_notice(self):
        r = self.service()
        r.wait = Mock(side_effect=[(page, None) for page in (
            "pickup_login pickup_x", "monthly_calendar monthly_login pickup_x",
            "gem_pass gem_pass_x", daily.REWARD, daily.HOME, "notice close",
            daily.HOME, daily.HOME)])
        r.send = Mock()
        r.lobby()
        self.assertEqual([c.args[2] for c in r.send.call_args_list],
                         [(1236, 42), (1236, 42), (1250, 30), (640, 649), (640, 649)])

    def test_upgrade_and_atomicity(self):
        self.p.path.write_text('["drills","mission"]')
        self.folder.joinpath("pending.json").write_text('{"effect":"exercise:2"}')
        j = Progress(self.folder)
        self.assertEqual(j.effect, "exercise:2")
        with self.assertRaises(RuntimeError):
            j.finish()
        with self.assertRaises(RuntimeError):
            j.start(["dig"])
        j.path.with_suffix(".tmp").write_text("{")
        self.assertEqual(Progress(self.folder).effect, "exercise:2")

    def test_outage_does_not_replay_completed_or_drop_later_steps(self):
        self.p.start(["dig", "mail", "mission"])
        self.p.finish()
        r = self.service()
        r.lobby = Mock()
        r.mail = Mock(side_effect=runner.Disconnected("offline"))
        # A moving fake home page never counts as a return to the title.
        r.nav = Mock(side_effect=runner.WaitExpired("title never appeared"))
        fresh = self.service()
        fresh.lobby = Mock()
        fresh.mail = Mock()
        fresh.mission = Mock()
        fresh.wait = Mock()
        with patch("main.recover"), patch("main.new_session", return_value=fresh) as reboot:
            main.run(r)
        reboot.assert_called_once()
        r.nav.assert_called_once_with(runner.NETWORK, (640, 547), "title", timeout=45)
        fresh.lobby.assert_called_once()
        fresh.mail.assert_called_once()
        fresh.mission.assert_called_once()
        saved = Progress(self.folder)
        self.assertFalse(saved.queue)
        self.assertEqual([i["step"] for i in saved.data["completed"]], ["dig","mail","mission"])

    def test_tower_disconnect_prefers_title_and_preserves_submission(self):
        self.p.start(["simulation"])
        r = self.service()
        r.nav, r.lobby, r.wait = Mock(), Mock(), Mock()

        def tower():
            if not r.progress.pending:
                r.progress.mark("attack", "sim:2:155:5", "after")
                raise runner.Disconnected("offline")
            self.assertEqual(r.progress.effect, "sim:2:155:5")
            r.ack("verified on re-entry")

        r.simulation = tower
        with patch("main.recover"), patch("main.time.sleep"), patch("main.new_session") as reboot:
            main.run(r)
        reboot.assert_not_called()
        r.nav.assert_called_once_with(runner.NETWORK, (640, 547), "title", timeout=45)
        r.lobby.assert_called_once()
        self.assertFalse(r.progress.queue)

    def test_stuck_budget_stops(self):
        self.p.start(["mail"])
        r = self.service()
        r.mail = Mock(side_effect=runner.WaitExpired("stuck"))
        r.lobby = Mock()
        with patch("main.recover"), patch("main.new_session", return_value=r) as restart:
            with self.assertRaisesRegex(runner.Stop, "额度"):
                main.run(r, budget=1)
        restart.assert_called_once()
        self.assertEqual(Progress(self.folder).queue, ["mail"])

    def test_after_battle_server_charged(self):
        self.p.start(["drills"])
        self.p.mark("battle attack", "exercise:1", "before")
        r = self.service()
        r.exercise_count = Mock(return_value=(0, None))
        r.send = Mock()
        r.exercise(0)
        r.send.assert_not_called()
        self.assertTrue(Progress(self.folder).done("exercise:1"))
        self.assertIsNone(Progress(self.folder).pending)

    def test_charged_battle_with_late_circle_credit_does_not_repeat(self):
        self.p.start(["drills"])
        self.p.mark("battle attack", "exercise:5", "before")
        r = self.service()
        r.exercise_count = Mock(return_value=(4, None))
        r.send = Mock()
        self.assertEqual(r.exercise(1), 1)
        r.send.assert_not_called()
        self.assertTrue(Progress(self.folder).done("exercise:5"))

    def test_drills_use_all_remaining_attempts_for_one_circle_mission(self):
        for count in (5, 3, 0):
            with self.subTest(count=count):
                self.p.start(["drills"])
                r = self.service()
                r.check_drills = Mock(side_effect=[{"need": 1}, {"need": 0}])
                r.quest = Mock()
                r.home = Mock()
                r.nav = Mock(return_value=("battle attack", None))
                r.has = Mock(return_value=True)
                r.wait = Mock()
                readings = [(count, None)]
                for before in range(count, 0, -1):
                    readings.extend([(before, None), (before - 1, None)])
                r.exercise_count = Mock(side_effect=readings)
                r.send = Mock(side_effect=lambda rule, a, xy, **kw:
                              r.progress.mark(rule, kw["effect"], "after"))
                r.drills()
                effects = [call.kwargs["effect"] for call in r.send.call_args_list]
                self.assertEqual(effects, [f"exercise:{n}" for n in range(count, 0, -1)])
                self.assertIsNone(r.progress.pending)

    def test_drills_resume_after_circle_credit_and_pending_sortie(self):
        self.p.start(["drills"])
        self.p.record("circle_before", {"need": 1})
        self.p.mark("battle attack", "exercise:3", "before")
        self.p.resolve("exercise:3", "exercise:2")
        self.p.mark("battle attack", "exercise:2", "before")
        r = self.service()
        r.check_drills = Mock(return_value={"need": 0})
        r.quest = Mock()
        r.home = Mock()
        r.nav = Mock(return_value=("battle attack", None))
        r.has = Mock(return_value=True)
        r.wait = Mock()
        r.exercise_count = Mock(side_effect=[(1, None), (1, None), (0, None)])
        r.send = Mock(side_effect=lambda rule, a, xy, **kw:
                      r.progress.mark(rule, kw["effect"], "after"))
        r.drills()
        r.send.assert_called_once()
        self.assertEqual(r.send.call_args.kwargs["effect"], "exercise:1")
        self.assertTrue(r.progress.done("exercise:2"))
        self.assertTrue(r.progress.done("exercise:1"))

    def test_never_scroll_or_scan_weekly(self):
        r = self.service()
        r.send = Mock()
        r.wait = Mock()
        with self.assertRaises(runner.Stop):
            circle_tasks.find_card(r, circle_tasks.WEEK, circle_tasks.DRILL)
        r.wait.assert_not_called()
        r.send.assert_not_called()

    def test_drill_needs_consistent_row(self):
        row = circle_tasks.Row("戦術演習に1回挑戦する", "0/1", "挑戦")
        self.assertEqual(row.counts(circle_tasks.DRILL, 1), (0, 1))
        for fraction, action in (("0/1", "受取"), ("1/1", "挑戦"), ("0/5", "挑戦"), ("", "挑戦")):
            with self.assertRaises(runner.Stop):
                circle_tasks.Row(row.title, fraction, action).counts(circle_tasks.DRILL, 1)

    def test_wrong_circle_balance_blocks_trade(self):
        r = self.service()
        r.integer = Mock(side_effect=[13, 3])
        with self.assertRaises(runner.Stop):
            circle_shop.check_cost(r, None, 13, 5, 378)

    def test_after_battle_server_did_not_charge(self):
        self.p.start(["drills"])
        self.p.mark("battle attack", "exercise:1", "before")
        r = self.service()
        r.exercise_count = Mock(side_effect=[(1,None), (1,None), (0,None), (0,None)])
        r.has = Mock(return_value=True)
        r.nav = Mock(return_value=("battle attack", None))
        r.wait = Mock()
        r.send = Mock(side_effect=lambda rule, a, xy, **kw:
                      r.progress.mark(rule, kw["effect"], "after"))
        r.exercise(1)
        r.send.assert_called_once()
        self.assertEqual(r.progress.data["verified"]["exercise:1"], "exercise:0")

    def test_changed_count_stops_without_click(self):
        self.p.start(["drills"])
        self.p.mark("battle attack", "exercise:1", "before")
        r = self.service()
        r.send = Mock()
        r.exercise_count = Mock(return_value=(5, None))
        with self.assertRaises(runner.Stop):
            r.exercise(1)
        r.send.assert_not_called()
        self.assertEqual(Progress(self.folder).effect, "exercise:1")

    def test_same_session_cannot_replay_pending(self):
        self.p.start(["mail"])
        self.p.mark("mail shared", "world mail", "after")
        with self.assertRaises(runner.Stop):
            self.service().reconcile("world mail", False)
        self.assertEqual(Progress(self.folder).effect, "world mail")

    def test_pending_daily_replaced_by_paid(self):
        self.p.start(["packs"])
        self.p.mark("buy", "daily", "before")
        r = self.service()
        r.nav = Mock()
        r.send = Mock()
        r.wait = Mock(return_value=(None, None))
        r.has = Mock(return_value=False)
        r.v = Mock()
        r.v.read.return_value = "1,000"
        r.packs()
        r.send.assert_not_called()
        self.assertIn("unconfirmed", Progress(self.folder).data["verified"]["daily"])

    @patch.object(daily.time, "sleep")
    def test_delayed_circle_chest(self, sleep):
        for page, task in ((daily.DAY, "maze"), (daily.WEEK, "circle")):
            with self.subTest(page=page):
                sleep.reset_mock()
                self.check_delayed_chest(page, task)
                self.assertEqual([c.args for c in sleep.call_args_list], [(4,), (4,)])

    def check_delayed_chest(self, page, task):
        self.p.start([task])
        r = self.service()
        r.nav, r.send, r.words = Mock(), Mock(), Mock()
        r.send.side_effect = lambda rule, a, xy, effect: r.progress.mark(rule, effect, "test")
        r.wait = Mock(side_effect=[(page + " claim", None), (daily.REWARD, None),
                                   (daily.REWARD, None), (page + " claimed", None)])
        r.claim(page)
        r.send.assert_called_once()
        self.assertEqual(r.nav.call_count, 2)
        self.assertIn(daily.REWARD, r.wait.call_args_list[2].args)
        self.assertTrue(Progress(self.folder).done(page))

    @patch.object(seven_days.time, "sleep")
    @patch.object(seven_days, "datetime")
    def test_calendar_waits_for_late_banner(self, clock, sleep):
        clock.now.return_value = seven_days.END - free_ten.timedelta(days=1)
        r = Mock()
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[265:285, 438:496, 0] = 230
        image[285:296, 627:648, 2] = 200
        r.has.side_effect = [True, False, True]
        r.wait.return_value = (seven_days.PANEL, image)
        seven_days.run(r)
        r.nav.assert_called_with(seven_days.LIST+" days_newyear", (810, 198), seven_days.PANEL)
        r.progress.record.assert_called_once_with("day_1", "clear")
        r.send.assert_not_called()

    @patch.object(story.time, "sleep")
    def test_story_leading_dash_requires_corroboration(self, sleep):
        for second in ("1-1", "1-2"):
            with self.subTest(second=second):
                r = Mock()
                r.wait.side_effect = [(story.PLAY, None), (story.CLEAR, None)]
                r.v.read.side_effect = ["-1-1", second, "CLEAR"]
                if second == "1-1":
                    story.run(r)
                    r.nav.assert_called_once()
                else:
                    with self.assertRaises(runner.Stop):
                        story.run(r)
                    r.nav.assert_not_called()

    def test_calendar_ignores_locked_days(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[265:285, 438:496, 0] = 230
        image[285:296, 748:769, 2] = 200
        self.assertEqual(list(seven_days.tabs(image)), [(1, 467, True), (2, 588, False)])

    @patch.object(simulation.time, "sleep")
    def test_tower_padded_label_still_requires_two_matching_reads(self, sleep):
        r = Mock()
        r.wait.return_value = (simulation.PREP, "frame")
        r.v.read.side_effect = ["本日あと4回", "", "シャイシミュレートSTAGE50"] * 2
        self.assertEqual(simulation.read(r, simulation.PREP), ((50, 4), "frame"))
        self.assertEqual([c.args[1] for c in r.v.read.call_args_list],
                         [simulation.COUNT, simulation.LABEL, simulation.LABEL_PADDED] * 2)

    def test_simulation_reentry(self):
        r = Mock()
        r.progress.effect = "sim:2:159:1"
        with patch.object(simulation, "read", return_value=((160, 0), None)):
            simulation.climb(r, 2)
        r.ack.assert_called_once()
        r.send.assert_not_called()

    def test_level_popup_during_victory(self):
        r = self.service()
        first, second = (np.zeros((720, 1280, 3), dtype=np.uint8) for _ in range(2))
        r.device.capture = Mock(side_effect=[first, second])
        r.send = Mock()
        r.has = lambda frame, key: key == ("level_popup level_rank" if frame is first else "report next")
        self.assertEqual(r.wait("report next")[0], "report next")
        r.send.assert_called_once_with("level_popup level_rank", first, (633, 272))

    @patch.object(runner.time, "sleep")
    def test_tower_milestone_sale_dismissed_before_victory(self, sleep):
        r = self.service()
        sale, result = object(), object()
        r.device.capture = Mock(side_effect=[sale, result])
        r.send = Mock()
        r.has = lambda frame, rule: rule == ("tower_sale overlay_x" if frame is sale else "report next")
        with patch.object(runner, "loading_hint", return_value=False):
            self.assertEqual(r.wait("report next"), ("report next", result))
        r.send.assert_called_once_with("tower_sale overlay_x", sale, (1236, 43), animated=True)

    def test_tower_exhaustion(self):
        r = Mock()
        r.progress.pending = None
        frames = [((150, 1), None), ((150, 1), None), ((151, 0), None)]
        with patch.object(simulation, "read", side_effect=frames):
            simulation.climb(r, 2)
        r.ack.assert_called_once_with({"stage": 151, "left": 0})
        self.assertEqual(r.send.call_count, 2)
        r.progress.record.assert_called_once_with("tower_2", {"stage": 151, "left": 0})

    def test_tower_refuses_mismatched_count(self):
        r = Mock()
        r.progress.pending = None
        with patch.object(simulation, "read", side_effect=[((151, 9), None), ((151, 8), None)]):
            with self.assertRaises(runner.Stop):
                simulation.climb(r, 2)
        r.send.assert_called_once()
        r.ack.assert_not_called()

    def test_tower_zero(self):
        r = Mock()
        r.progress.pending = None
        with patch.object(simulation, "read", return_value=((160, 0), None)):
            simulation.climb(r, 3)
        r.send.assert_not_called()

    def test_circle_entry_chest(self):
        r = self.service()
        r.nav = Mock(side_effect=[None, (daily.REWARD, None), (daily.DAY, None)])
        r.circle_day()
        self.assertIn(daily.REWARD, r.nav.call_args_list[1].args)
        r.nav.assert_called_with(daily.REWARD, (640, 649), daily.DAY, daily.WEEK)

    def test_weekly_clear_requires_weekly_text(self):
        r = self.service()
        r.v = Mock()
        r.v.match.return_value = True
        labels = {(103, 13, 132, 42): "ミッション", (5, 335, 136, 39): "ウィークリー",
                  (458, 476, 514, 47): "ウィークリーミッションをクリアしました！"}
        r.v.read.side_effect = lambda a, roi, **kw: labels.get(roi, "")
        r.words(None, "missions mw mission_clear")
        labels[(458, 476, 514, 47)] = "デイリーミッションをクリアしました！"
        with self.assertRaises(runner.Unsent):
            r.words(None, "missions mw mission_clear")

    def test_claimed_week_skips_day(self):
        self.p.start(["mission"])
        self.p.mark("missions mw claim", "missions mw", "before")
        r = self.service()
        r.nav = Mock()
        r.send = Mock()
        r.words = Mock()
        r.wait = Mock(return_value=("missions mw claimed", None))
        with patch.object(daily, "log") as logged:
            r.mission()
        logged.assert_called_with("weekly_status", cleared=False, outcome="nothing to claim")
        r.words.assert_called_once_with(None, "missions mw claim")
        r.send.assert_not_called()
        self.assertTrue(Progress(self.folder).done("missions mw"))

    def test_unverified_card_is_not_paid_or_free(self):
        self.p.start(["packs"])
        r = self.service()
        r.nav = Mock()
        r.send = Mock()
        r.wait = Mock(return_value=("shop pack_on daily", None))
        r.has = Mock(return_value=False)
        r.v = Mock()
        for price in ("", "無料", "1,00"):
            r.v.read.return_value = price
            with self.assertRaisesRegex(runner.Stop, "价格不明确"):
                r.packs()
        r.send.assert_not_called()
        self.assertFalse(r.progress.data["verified"])

    def test_failed_navigation_rechecks_source_before_retry(self):
        r = self.service()
        r.wait = Mock(side_effect=[("source",None),runner.WaitExpired(),
                                   ("source",None),("dest",None)])
        r.device.capture = Mock()
        r.has = Mock(return_value=True)
        r.send = Mock()
        r.nav("source", (1,1), "dest")
        self.assertEqual(r.send.call_count, 2)
        r.has.assert_called_once()

    def test_title_uses_world_label_when_id_ocr_fails(self):
        r = self.service()
        r.v = Mock()
        r.v.match.return_value = True
        r.v.read.side_effect = ["D:9ッブで表示", "ワールド01-05"]
        roi, pattern = runner.WORDS["title"]
        self.assertTrue(r.word_matches(None, "title", roi, pattern))
        r.v.match.return_value = False
        r.v.read.side_effect = ["D:9ッブで表示"]
        self.assertFalse(r.word_matches(None, "title", roi, pattern))

    def test_only_finish_disconnected_credited_result(self):
        self.p.start(["maze"])
        r = self.service()
        r.progress.data["interrupted"] = {"last_ui": maze.REPORT}
        r.wait = Mock(return_value=(maze.RESULT, None))
        r.nav = Mock()
        with self.assertRaises(runner.Stop):
            maze.enter(r, Mock(), 2)
        r.nav.assert_not_called()
        r.progress.data["verified"]["maze:1"] = "verified on re-entry"
        r.wait.side_effect = [(maze.RESULT, None), (maze.START, None)]
        r.nav.side_effect = [(maze.TUNE, None), (maze.FORMATION, None)]
        r.send = Mock()
        r.v = Mock()
        r.v.read.return_value = "エリア01"
        with patch.object(maze, "tune") as tune, patch.object(maze, "finish_run"):
            maze.enter(r, Mock(), 2)
        tune.assert_called_once_with(r)
        self.assertEqual(r.send.call_args.kwargs["effect"], "maze:2")

    def test_delayed_maze_entry_reward_is_closed_before_exploration(self):
        self.p.start(["maze"])
        r = self.service()
        frame = object()
        r.wait = Mock(return_value=(maze.START, None))
        r.nav = Mock(side_effect=[(maze.ENTRY_REWARD, None), (maze.START, None),
                                  (maze.FORMATION, frame), (maze.DAY, None)])
        r.send = Mock()
        r.v = Mock()
        r.v.read.return_value = "エリア01"
        with patch.object(maze, "travel") as travel:
            maze.enter(r, Mock(), 0)
        self.assertIn(maze.ENTRY_REWARD, r.nav.call_args_list[0].args)
        self.assertEqual(r.nav.call_args_list[1].args[:2], (maze.ENTRY_REWARD, (640, 649)))
        r.send.assert_called_once_with(maze.FORMATION, frame, (1161, 676),
                                       extra=[(705, 140, 157, 42)], effect="maze:0")
        travel.assert_called_once_with(r)

    def test_reused_pid_rejected(self):
        binding = lifecycle.Binding(5, 7, Path("game.exe"), "first")
        with patch.object(lifecycle.win32api,"OpenProcess", return_value=Mock()), \
             patch.object(lifecycle,"identity", return_value=lifecycle.Binding(
                 5, 7, binding.path, "second")), \
             patch.object(lifecycle.win32api,"TerminateProcess") as kill:
            with self.assertRaises(RuntimeError):
                lifecycle.terminate(binding)
            kill.assert_not_called()

    def test_idle_timer_resets_when_mouse_moves(self):
        positions = [(1,2), (1,2), (7,8), (7,8), (7,8), (7,8)]
        timer = iter(i*.1 for i in range(100))
        with patch.object(legacy.gui,"GetCursorPos",side_effect=positions) as pos, \
             patch.object(legacy.gui,"GetForegroundWindow",return_value=42), \
             patch.object(legacy.api,"GetLastInputInfo",return_value=1), \
             patch.object(legacy,"busy",return_value=False), \
             patch.object(legacy,"check_cancel"), \
             patch.object(legacy.time,"monotonic", side_effect=timer):
            sample = legacy.quiet(idle=.35)
        self.assertEqual(sample[0], (7,8))
        self.assertGreaterEqual(pos.call_count, 5)

    def test_cleanup_even_if_click_fails(self):
        with patch("legacy.notice") as view, patch("legacy.Mouse") as mouse:
            mouse.return_value.restore.return_value = {}
            with self.assertRaises(RuntimeError):
                with legacy.legacy_input(5, (10, 30), Mock()) as loan:
                    loan.submitted = True
                    raise RuntimeError("input failed")
            mouse.return_value.restore.assert_called_once()
            view.return_value.__exit__.assert_called_once()

    def test_no_mouse_warp_after_user_takes_over(self):
        m = legacy.Mouse.__new__(legacy.Mouse)
        m.position, m.point, m.game, m.focus = (10,20),(100,200),7,8
        with patch.object(legacy.gui,"GetCursorPos",return_value=(900,700)), \
             patch.object(legacy.gui,"GetForegroundWindow",return_value=9), \
             patch.object(legacy.api,"SetCursorPos") as warp, \
             patch.object(legacy.u,"SetForegroundWindow") as focus:
            self.assertTrue(m.restore()["cursor_taken"])
            warp.assert_not_called()
            focus.assert_not_called()


if __name__ == "__main__":
    unittest.main()
