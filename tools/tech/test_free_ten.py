"""Offline safety checks for the limited daily free pull."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

import free_ten as g
from tech_runtime import STEPS, Stop


class FreeTenTests(unittest.TestCase):
    def setUp(self):
        self.r = Mock()
        self.r.wait.return_value = ("", None)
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

    def test_reconnect_never_draws_again(self):
        self.r.progress.pending = {"effect": "free_ten"}
        self.r.progress.effect = "free_ten"
        with patch.object(g, "find", return_value=g.OFFER), self.assertRaises(Stop):
            g.run(self.r)
        self.r.send.assert_not_called()
