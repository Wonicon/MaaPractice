"""Offline checks for lobby badges and reward-only controls."""
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

import inbox
import mission
from tech_runtime import Stop


def frame(*points):
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    for point in points:
        cv2.circle(a, point, 9, (137, 58, 255), -1)
    return a


class InboxTests(TestCase):
    def setUp(self):
        self.r = Mock()
        self.r.progress.pending = None
        self.r.progress.data = {"verified": {}}
        self.r.has.return_value = False

    def test_displaced_promotions_do_not_block_cleanup(self):
        with patch.object(inbox, "home", return_value=frame((1133, 87), (1243, 87))):
            inbox.cleanup(self.r)
        self.r.nav.assert_not_called()
        self.r.wait.assert_not_called()
        self.r.send.assert_not_called()
        for name in ("subscription", "sale"):
            self.r.progress.record.assert_any_call(name, "skipped: shortcut changed")

    def test_badges_exclude_inventory(self):
        a = frame((540, 532), (615, 532), (690, 532), (839, 532), (1044, 542))
        self.assertEqual(inbox.visible(a), ["news", "gift", "mission", "pass"])
        self.assertEqual(inbox.visible(frame((690, 532))), [])

    def test_offset_background_and_hollow_pass_digit(self):
        a = frame((626, 533))
        cv2.circle(a, (1044, 542), 8, (137, 58, 255), -1)
        cv2.circle(a, (1044, 542), 6, (255, 255, 255), -1)
        self.assertEqual(inbox.visible(a), ["pass"])

    def test_unread_to_read(self):
        a = frame()
        self.r.wait.side_effect = [(inbox.NEWS+" news_read", a),
                                   (inbox.NEWS+" news_done", a), ("home", a)]
        self.r.read.side_effect = ["お知らせ", "一括既読"]
        with patch.object(inbox, "log"):
            inbox.news(self.r)
        self.assertEqual(self.r.send.call_args.args[2], (218, 601))
        self.r.progress.record.assert_called_once_with("news", "read")

    def test_empty_gift_box(self):
        self.r.wait.return_value = inbox.EMPTY, frame()
        inbox.gifts(self.r)
        self.r.send.assert_not_called()

    def test_gift_receipt_and_empty(self):
        a = frame()
        self.r.wait.side_effect = [(inbox.GIFTS, a), (inbox.RECEIPT, a), (inbox.EMPTY, a)]
        self.r.read.side_effect = ["プレゼントボックス", "一括受取"]
        inbox.gifts(self.r)
        self.assertEqual(self.r.send.call_args.kwargs["effect"], "gift_batch_0")
        self.r.ack.assert_called_once_with("received")

    def test_wrong_gift_button_stops(self):
        self.r.wait.return_value = inbox.GIFTS, frame()
        self.r.read.side_effect = ["プレゼントボックス", "購入"]
        with self.assertRaises(Stop):
            inbox.gifts(self.r)
        self.r.send.assert_not_called()

    def test_pass_never_uses_premium_button(self):
        self.r.has.return_value = True
        self.r.read.side_effect = ["シーズンパス", "プレミアムパスを購入"]
        with self.assertRaises(Stop):
            inbox.claim_pass(self.r, frame((1256, 630)))
        self.r.send.assert_not_called()

    def test_season_claim_and_disabled(self):
        a = frame((1256, 630))
        self.r.has.return_value = True
        self.r.read.side_effect = ["シーズンパス", "報酬一括受け取り"]
        self.r.wait.side_effect = [(inbox.PASS+" pass_claim", a), (inbox.RECEIPT, a),
                                   (inbox.PASS+" pass_off", frame())]
        inbox.season_pass(self.r)
        self.assertEqual(self.r.send.call_args.args[2], (1153, 657))
        self.r.ack.assert_called_once_with("received")

    @patch("mission.time.sleep")
    def test_scroll_to_event_then_claim_two_batches(self, sleep):
        off, on = mission.PANEL+" claim_off", mission.PANEL+" claim"
        a, b = frame(), frame((358, 400))
        b[110:145, 175:300] = 255
        self.r.wait.side_effect = [(off, a), (off, b), (on, b), (inbox.RECEIPT, a),
                                   (on, b), (inbox.RECEIPT, a), (off, a), (off, a)]
        self.r.read.side_effect = ["ミッション", "一括受取"]*2
        self.r.ack.side_effect = lambda result: self.r.progress.data["verified"].update(
            {self.r.send.call_args.kwargs["effect"]: result})
        mission.collect(self.r)
        self.assertEqual(self.r.scroll.call_count, 2)
        self.assertEqual(self.r.send.call_args_list[0].args[2], (252, 429))
        self.assertEqual(list(self.r.progress.data["verified"]), ["mission_batch_0", "mission_batch_1"])

    def test_partial_badge(self):
        self.assertEqual(mission.targets(frame((358, 551))), [550])

    def test_wrong_panel_never_claims(self):
        self.r.wait.return_value = mission.PANEL+" claim", frame()
        self.r.read.return_value = "ショップ"
        with self.assertRaises(Stop):
            mission.collect(self.r)
        self.r.send.assert_not_called()
