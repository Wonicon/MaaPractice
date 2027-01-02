"""Offline safety checks for the limited daily free pull."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

import free_ten as g
from tech_runtime import STEPS, Stop


class FreeTenTests(unittest.TestCase):
    def setUp(self):
        self.r = Mock()
        self.r.wait.return_value = ("", np.zeros((720, 1280, 3), np.uint8))
        self.r.progress.done.return_value = False
        self.r.progress.pending = None
        self.enterContext(patch.object(g.time, "sleep"))

    def test_daily_before_missions(self):
        self.assertEqual(STEPS[-2:], ("free_ten", "mission"))

    def test_wheel_stops_at_used_offer(self):
        r = self.r
        first = np.zeros((720, 1280, 3), np.uint8)
        used = first+50
        r.wait.side_effect = [(g.PAGE, item) for item in (first, first, used, used)]
        r.has.side_effect = lambda a, rule: a is used and rule == g.USED
        g.run(r)
        r.scroll.assert_called_once()
        self.assertEqual(r.scroll.call_args.args[-1], -120)
        r.send.assert_not_called()
        r.progress.record.assert_called_once_with("free_ten", "already drawn")

    def test_absent_at_end(self):
        self.r.wait.return_value = (g.PAGE, np.zeros((720, 1280, 3), np.uint8))
        self.r.has.return_value = False
        g.run(self.r)
        self.r.send.assert_not_called()
        self.assertEqual(self.r.scroll.call_count, 2)

    def test_short_balance_trims_only_blank_columns(self):
        frame = np.full((720, 1280, 3), 232, np.uint8)
        frame[363:382, 647:689] = 90
        frame[363:382, 734:776] = 90
        self.r.read.return_value = "200"
        for box, start in ((g.BEFORE, 639), (g.AFTER, 726)):
            self.assertEqual(g.balance(self.r, frame, box), 200)
            self.assertEqual(self.r.read.call_args.args[1], (start, 354, 58, 36))
        # A leading digit outside that crop must still reach the OCR engine.
        frame[363:382, 600:608] = 95
        g.balance(self.r, frame, g.BEFORE)
        self.assertEqual(self.r.read.call_args.args[1], g.BEFORE)

    def test_animation_requires_same_readable_quota(self):
        self.r.read.side_effect = ["40回", "40回", "40回", "30回", "40回", ""]
        self.assertTrue(g.same_quota(self.r, "before", "after"))
        self.assertFalse(g.same_quota(self.r, "before", "after"))
        with self.assertRaises(Stop):
            g.same_quota(self.r, "before", "after")

    def test_no_gems_or_tickets(self):
        for label, after in [("チケットでガチャを10回引けます", "6490"),
                             ("無料でガチャを10回引けます", "3490")]:
            self.r.read.side_effect = [label, "引きますか？", "無償", "ガチャを引く", "6490", after]*2
            with self.assertRaises(Stop):
                g.submit(self.r, 6490, 50)
        self.r.send.assert_not_called()

    def test_confirm_and_receipt(self):
        r = self.r
        r.read.side_effect = (["無料でガチャを10回引けます", "引きますか？", "無償", "ガチャを引く",
                               "6490", "6490"]*2 + ["あと40回", "6,490"]*2)
        g.submit(r, 6490, 50)
        self.assertEqual(r.send.call_args.kwargs["effect"], "free_ten")
        r.progress.data = {"observations": {"free_ten": {"gems": 6490, "remaining": 50}}}
        g.receipt(r, g.RESULT, g.QUOTA)
        r.ack.assert_called_once_with({"gems": 6490, "remaining": 40})

    def test_single_row_and_alternate_skip_still_require_receipt(self):
        r = self.r
        skip = "gc_skip_icon gc_skip_text"
        r.wait.side_effect = [(skip, None)] + [(g.SINGLE_ROW, None)]*3
        r.progress.data = {"observations": {"free_ten": {"gems": 410, "remaining": 40}}}
        r.read.side_effect = ["あと30回", "410"]*2
        g.finish(r)
        self.assertIn(skip, r.wait.call_args_list[0].args)
        self.assertIn(g.SINGLE_ROW, r.wait.call_args_list[1].args)
        r.send.assert_called_once_with(skip, None, (1187, 32))
        r.ack.assert_called_once_with({"gems": 410, "remaining": 30})
        r.nav.assert_called_once_with(g.SINGLE_ROW+" ev_story_home", (139, 648), "home", timeout=50)

    def test_reconnect_never_draws_again(self):
        self.r.progress.pending = {"effect": "free_ten"}
        self.r.progress.effect = "free_ten"
        with patch.object(g, "find", return_value=g.OFFER), self.assertRaises(Stop):
            g.run(self.r)
        self.r.send.assert_not_called()
