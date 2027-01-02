"""Offline tests. No real game input."""
import unittest
from unittest.mock import Mock, patch

import episode as ep
import main
from tech_runtime import Stop


class Episodes(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("episode.log"))
        self.r = Mock()
        self.r.wait.return_value = (None, object())

    def test_manual_only(self):
        self.assertIn("episode", main.TASKS)
        self.assertNotIn("episode", main.STEPS)

    def test_consensus(self):
        self.r.read.side_effect = ["58", "58", "8", "", "4", "7"]
        self.assertEqual(ep.level(self.r, None), 58)
        with self.assertRaises(Stop):
            ep.level(self.r, None)

    def test_no_replay(self):
        with patch("episode.reward", side_effect=["paid"]*3 + ["none"]*2):
            self.assertEqual(ep.read_all(self.r), 0)
        self.r.send.assert_not_called()

    def test_skip_only_with_reward_and_verify(self):
        before = ["paid", "fresh", "paid", "none", "none"]
        after = ["paid"]*3 + ["none"]*2
        with patch("episode.reward", side_effect=before + ["paid"] + after):
            self.assertEqual(ep.read_all(self.r), 1)
        self.assertEqual([c.args[0] for c in self.r.send.call_args_list],
                         [ep.LIST, ep.PLAY, ep.STORY, ep.SKIP, ep.RECEIPT])
        self.assertEqual(self.r.send.call_args_list[0].args[2], (603, 300))

    def test_no_second_submission_when_unconfirmed(self):
        with patch("episode.reward", return_value="fresh"), self.assertRaises(Stop):
            ep.read_all(self.r)
        self.assertEqual(self.r.send.call_count, 5)

    def test_gifts_preview_exactly_seven(self):
        with patch("episode.preview", side_effect=range(1, 8)):
            ep.select(self.r, 1)
        self.assertEqual(self.r.send.call_count, 6)
        for call in self.r.send.call_args_list:
            self.assertEqual(call.args[2], (745, 511))

    def test_preview_drift_never_sends(self):
        with patch("episode.preview", side_effect=[5, 7]), self.assertRaises(Stop):
            ep.select(self.r, 5)
        self.assertEqual(self.r.send.call_count, 1)

    def test_level_and_loop(self):
        r = self.r
        with patch("episode.identity", side_effect=[("a", "A"), ("b", "B"), ("x", "A")]), \
             patch("episode.level", side_effect=[1, 58, 7]), \
             patch("episode.raise_love") as give, patch("episode.read_all", return_value=0) as read, \
             patch("episode.following"), patch("episode.similarity", return_value=.93):
            self.assertEqual(ep.walk(r, "battle"), 2)
        self.assertEqual(read.call_count, 2)
        give.assert_called_once()
        self.assertEqual(give.call_args.args[-1], 1)
