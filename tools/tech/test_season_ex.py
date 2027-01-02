"""EX first-clear and sweep invariants without desktop input."""
import unittest
from unittest.mock import Mock, patch, call

import season
import season_ex as ex
from tech_runtime import Stop
from test_season import frame


class ExTests(unittest.TestCase):
    def setUp(self):
        self.r = Mock()
        self.r.progress.data = {"observations": {}}
        self.r.progress.pending = None
        self.enterContext(patch.object(ex.time, "sleep"))

    def test_route_preserves_raid_and_checks_mode_on_resume(self):
        r = self.r
        r.wait.return_value = (season.HUB, None)
        r.has.side_effect = lambda a, key: key == ex.ENTRY
        self.assertEqual([name for name, _ in season.steps(r)],
                         ["story", "ex", "missions", "ex_bonus", "exchange"])
        r.progress.data["observations"]["battle"] = "raid"
        with self.assertRaises(Stop):
            season.battle_step(r)

    def test_single_digit_badge_fallback_requires_same_count(self):
        with patch.object(ex, "number", return_value=9), patch.object(ex, "tickets", return_value=15):
            self.r.read.side_effect = ["", "9回分", "スキップ", "EXバトル2"]
            self.assertEqual(ex.selector(self.r, None), (2, 15, 9))
            self.r.read.side_effect = ["", "8回分"]
            with self.assertRaises(Stop):
                ex.selector(self.r, None)

    def test_pink_pass_only_in_ex_ticket_slot(self):
        a = frame()
        icon = season.template("ex_pass_pink")
        a[26:50, 780:809] = icon
        self.assertFalse(season.match(a, "ex_pass"))
        a[26:50, 846:875] = icon
        self.assertTrue(season.match(a, "ex_pass"))

    def test_only_rank_s_qualifies(self):
        a = frame()
        for cx in (152, 391):
            a[262:310, cx-22:cx+21] = season.template("boss")
            a[319:338, cx-10:cx+10] = (0, 190, 255)
        a[319:338, 118:136] = (150, 65, 255)
        self.r.read.return_value = "E×バトル３"
        self.assertEqual(ex.cleared(self.r, a), {3: 152})

    def test_first_clear_refund_must_advance(self):
        r = self.r
        r.progress.effect = "season_ex_0_1"
        r.progress.data["observations"][r.progress.effect] = dict(before=76, lane=0, stage=1)
        for args in [(1, 2, 85), (0, 1, 85), (0, 2, 76)]:
            with self.assertRaises(Stop):
                ex.reconcile(r, *args)
        r.ack.assert_not_called()
        ex.reconcile(r, 0, 2, 85)
        r.ack.assert_called_once_with(dict(after=85, reward=10))

    def test_power_gap_returns_to_board(self):
        r = self.r
        r.wait.return_value = (ex.BOARD, None)
        r.read.return_value = "EXバトル5"
        with patch.object(ex, "next_stage", return_value=(631, 281)), \
                patch.object(ex, "open_stage", return_value=112), \
                patch.object(ex, "verify", return_value=((5, 112, 120000, 77666), None)):
            ex.advance(r, 0)
        r.send.assert_not_called()
        r.nav.assert_called_once_with(ex.DECK, (59, 666), ex.BOARD)

    def test_first_stage_trial_stops_before_second_stage(self):
        r = self.r
        r.device.try_first_ex = True
        r.progress.record.side_effect = r.progress.data["observations"].__setitem__
        r.wait.side_effect = [(ex.BOARD, None), (ex.RESULT, None), (ex.DECK, None)]
        r.read.return_value = "EXバトル1"
        with patch.object(ex, "next_stage", return_value=(631, 281)), \
                patch.object(ex, "open_stage", return_value=98), patch.object(ex, "log"), \
                patch.object(ex, "launch") as launch, patch.object(ex, "verify", side_effect=[
                    ((1, 98, 35000, 26000), None), ((2, 107), None)]):
            self.assertEqual(ex.advance(r, 0)["stage"], 1)
            launch.assert_called_once()
        self.assertEqual(r.progress.data["observations"]["ex_trial"], 0)

    def test_defeat_returns_to_list_and_checks_tickets(self):
        r = self.r
        p = r.progress
        p.pending = {"session": 9}
        r.device.target.created = 9
        p.effect = "season_ex_0_1"
        p.data["observations"][p.effect] = dict(stage=1, lane=0, before=98)
        r.wait.side_effect = [(ex.DEFEAT, None), (ex.BOARD, None)]
        r.read.return_value = "EXバトル1"
        with patch.object(ex, "open_stage", return_value=98), \
                patch.object(ex, "next_stage", return_value=(300, 281)):
            ex.finish_defeat(r, ex.TIPS, None)
        r.ack.assert_called_once_with(dict(result="defeat", after=98))
        self.assertEqual(r.send.call_args_list, [
            call(ex.TIPS, None, (639, 671), animated=True),
            call(ex.DEFEAT, None, (781, 534), extra=(ex.LOST_NAME,))])

    def test_prior_trial_never_issues_another_challenge(self):
        r = self.r
        r.device.try_first_ex = True
        r.progress.data["observations"]["ex_trial"] = 0
        r.read.return_value = "EXバトル1"
        r.wait.return_value = (ex.BOARD, None)
        with patch.object(ex, "next_stage", return_value=(300, 281)), \
                patch.object(ex, "open_stage", return_value=98), \
                patch.object(ex, "verify", return_value=((1, 98, 35000, 26000), None)):
            ex.advance(r, 0)
        r.send.assert_not_called()

    def test_skip_only_if_every_open_first_stage_is_blocked(self):
        r = self.r
        r.wait.return_value = (ex.BOARD, None)
        limit = dict(stage=1, team=26000, power=35000, tickets=98)
        with patch.object(ex, "open_board", side_effect=[True, False, True, True]), \
                patch.object(ex, "advance", side_effect=[limit, limit, None]), \
                patch.object(ex, "cleared", return_value={}), patch.object(ex, "back_to_hub"), \
                patch.object(ex, "sweep_stage") as sweep, patch.object(ex, "log"):
            ex.battles(r)
            r.progress.record.assert_called_once_with("ex_blocked", [limit])
            with self.assertRaises(Stop):
                ex.battles(r)
            r.progress.data["observations"]["ex_blocked"] = [limit]
            ex.bonus(r)
            sweep.assert_not_called()

    def test_112_tickets_in_three_batches_with_sticky_counter(self):
        r = self.r
        state = [3, 112, 1]
        r.wait.return_value = (ex.SWEEP, None)

        def click(rule, a, xy, **kw):
            if xy == (947, 670):
                state[2] = state[2]-1 or 50

        def submit(r, lane, n, before, cost):
            state[1] -= cost
            return state[1]

        r.send.side_effect = click
        with patch.object(ex, "selector", side_effect=lambda r, a: tuple(state)), \
                patch.object(ex, "submit", side_effect=submit) as submit_mock:
            ex.sweep(r, 0, 3, 112)
        self.assertEqual(submit_mock.call_args_list, [call(r, 0, 3, 112, 50),
                                                     call(r, 0, 3, 62, 50),
                                                     call(r, 0, 3, 12, 12)])

    def test_skip_confirmation_mismatch(self):
        self.r.wait.return_value = ("tr_confirm", None)
        self.r.read.side_effect = ["クエストを50回スキップしますか？", "50回"]*2
        with self.assertRaises(Stop):
            ex.submit(self.r, 0, 3, 12, 12)
        self.r.send.assert_not_called()

    def test_no_repeat_when_debit_unverified(self):
        r = self.r
        r.progress.effect = "season_ex_skip_0_3_112"
        r.progress.data["observations"][r.progress.effect] = dict(before=112, cost=50, lane=0, stage=3)
        with patch.object(ex, "verify", return_value=((3, 112), None)), self.assertRaises(Stop):
            ex.check_skip(r, 0)
        r.ack.assert_not_called()
        r.send.assert_not_called()
