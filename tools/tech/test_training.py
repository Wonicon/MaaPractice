"""Offline tests only. Replay uses the local April/July captures when available."""
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

from device import ROOT, check_job
from progress import Progress
from replay import Replay
from tech_runtime import OUT, Runner, Stop
import training as tr

ARCHIVE = ROOT.parent / "MaaPractice/resource/debug/vision"
FAILURE = ROOT.parent / "MaaXXX-Techcronoss/debug/on_error/2026.07.02-21.55.29.712_增加次数.png"


def decode(path):
    # Old debug JPEGs include a copy of the matched template to the right.
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)[:720, :1280].copy()


class TrainingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.tmp = temp.name
        self.p = Progress(self.tmp, steps=("reinforce",))
        self.p.start(["reinforce"])
        self.r = Mock()
        self.r.progress = self.p
        self.r.device.target.created = 2
        self.r.ack.side_effect = lambda result: self.p.resolve(self.p.effect, result)
        for name in ("training.time", "training.log", "tech_runtime.log"):
            mock = patch(name)
            mock.start()
            self.addCleanup(mock.stop)

    def pending(self):
        self.p.record("train:level", dict(before=500, cost=240, count=2))
        self.p.mark("tr_confirm", "train:level", 1)

    def test_recovery_debit(self):
        self.pending()
        tr._recover(self.r, "train:level", 260)
        self.assertTrue(self.p.done("train:level"))
        self.r.send.assert_not_called()

    def test_recovery_no_debit(self):
        self.pending()
        tr._recover(self.r, "train:level", 500)
        self.assertFalse(self.p.done("train:level"))
        self.assertIsNone(self.p.effect)

    def test_recovery_mismatch(self):
        self.pending()
        for session, name, count in [(1, "level", 500), (2, "level", 259), (2, "love", 260)]:
            self.r.device.target.created = session
            with self.assertRaises(Stop):
                tr._recover(self.r, "train:" + name, count)
            self.assertEqual(self.p.effect, "train:level")
        self.r.send.assert_not_called()

    def test_resume_only_visits_unverified_category(self):
        self.pending()
        for k in ("love", "limit", "skill"):
            self.p.record("train:"+k, dict(before=0, skipped="insufficient"))
        self.r.progress = Progress(self.tmp, steps=("reinforce",))
        self.r.wait.return_value = ("tr_map_level", None)
        self.r.ack.side_effect = lambda result: self.r.progress.resolve("train:level", result)
        with patch.object(tr, "_stable", return_value=((260, ()), None)):
            tr.train(self.r)
        self.r.send.assert_not_called()
        self.assertTrue(self.r.progress.done("train:level"))
        self.assertEqual([call.args[0] for call in self.r.nav.call_args_list],
                         ["tr_hub", "tr_map_level"])

    def test_bad_count_or_price(self):
        before = (1, 120, 500, 678, (940, 559, 55, 22), ())
        for second in ((1, 120, 500), (2, 120, 500), (2, 240, 260)):
            with patch.object(tr, "_stable", side_effect=[
                    (before, None), ((*second, 678, (), ()), None)]):
                with self.assertRaises(Stop):
                    tr._sweep(self.r, "tr_map_level", "train:level", 500)
                self.r.send.assert_called_once()
                self.assertEqual(self.r.send.call_args.args[2], (1020, 678))
                self.r.send.reset_mock()
                self.assertIsNone(self.p.effect)

    def test_shortage_never_opens_shop(self):
        with patch.object(tr, "_stable", return_value=((1, 120, 200, 678, (), ()), None)):
            tr._sweep(self.r, "tr_map_level", "train:level", 200)
        self.r.send.assert_not_called()
        self.assertEqual(self.p.data["observations"]["train:level"]["skipped"], "insufficient")
        self.assertTrue(all(call.args[1] == tr.BACK for call in self.r.nav.call_args_list))

    def test_starts_at_two_and_preserves_uncertain_submission(self):
        values = (2, 240, 500, 678, (940, 559, 55, 22), ())
        self.r.wait.side_effect = [("tr_confirm", None), ("tr_result", None)]
        self.r.send.side_effect = lambda rule, a, xy, effect=None, **kw: self.p.mark(rule, effect, 2)
        with patch.object(tr, "_stable", side_effect=[(values, None), (2, None), (261, None)]):
            with self.assertRaises(Stop):
                tr._sweep(self.r, "tr_map_level", "train:level", 500)
        self.assertEqual([call.args[2] for call in self.r.send.call_args_list],
                         [(968, 620), (757, 565)])
        self.assertEqual(self.p.effect, "train:level")
        self.assertEqual(self.p.data["observations"]["train:level"]["cost"], 240)
        self.r.ack.assert_not_called()

    def test_wrong_or_empty_confirmation_cannot_commit(self):
        for question, count in [("", ""), ("クエストを1回スキップしますか？", "2回"),
                                ("クエストを2回スキップしますか？", "1回")]:
            self.r.read.side_effect = lambda a, roi, **kw: question if roi == tr.PROMPT else count
            self.assertIsNone(tr._confirm_two(self.r, None))

    def test_bad_selection(self):
        blank = np.zeros((720, 1280, 3), np.uint8)
        for positions in [(), (10,), (123, 320), (123, 362)]:
            with self.assertRaises(Stop):
                tr._choose(positions, blank)
        for name in ("tr_hub", "tr_prep", "tr_map_level", "tr_confirm", "tr_result", "tr_short"):
            self.assertFalse(tr.match(name, blank))

    def runner(self):
        Tasker.set_log_dir(self.tmp)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        ctrl = Replay()
        ctrl.before = ctrl.after = np.zeros((720, 1280, 3), np.uint8)
        check_job(ctrl.post_connection())
        device = SimpleNamespace(ctrl=ctrl, target=SimpleNamespace(created=2))
        return Runner(device, self.p)

    @unittest.skipUnless(FAILURE.is_file(), "July skill skip capture unavailable")
    def test_july_two_skip_failure(self):
        a = decode(FAILURE)
        self.assertTrue(tr.match("tr_prep", a))
        self.assertEqual(tr._selector(self.runner(), a)[:4], (2, 240, 542, 678))

    @unittest.skipUnless(all((OUT / f"{n}.png").is_file()
                             for n in ("map_check2", "level2", "level_confirm")),
                         "current Techcronoss captures unavailable")
    def test_current_layout(self):
        r = self.runner()
        first, second, confirm = [decode(OUT / f"{n}.png")
                                  for n in ("map_check2", "level2", "level_confirm")]
        for image in (first, second):
            self.assertTrue(r.has(image, "tr_prep"))
            self.assertFalse(r.has(image, "tr_confirm"))
        one, two = tr._selector(r, first), tr._selector(r, second)
        self.assertEqual((one[0], one[1], one[3]), (1, 160, 670))
        self.assertEqual(two[:4], (2, 320, one[2], 670))
        self.assertEqual(one[4][0]+80, 1052)
        self.assertEqual(two[4][0]+28, 1000)
        self.assertTrue(r.has(confirm, "tr_confirm"))
        self.assertFalse(r.has(confirm, "tr_prep"))
        self.assertEqual(tr._confirm_two(r, confirm), 2)
        self.assertEqual(r.device.ctrl.clicks, [])

    @unittest.skipUnless(all((OUT / f"{n}.png").is_file() for n in ("map_check", "love_check")),
                         "current course maps unavailable")
    def test_map_category_and_cleared_choice(self):
        r = self.runner()
        for name, course in (("map_check", "level"), ("love_check", "love")):
            a = decode(OUT / f"{name}.png")
            self.assertEqual([k for k in tr.COURSES if tr.match("tr_map_"+k, a)], [course])
            tickets, stages = tr._map(r, a)
            self.assertGreater(tickets, 0)
            self.assertEqual(tr._choose(stages, a), (780, 281))
            self.assertFalse(tr.match("tr_prep", a))

    @unittest.skipUnless(ARCHIVE.is_dir(), "April Techcronoss captures unavailable")
    def test_four_historical_courses(self):
        r = self.runner()
        # Each row records the current frame and the only accepted click.
        steps = iter([
            (138, (254, 382)), (145, (671, 281)), (150, (1020, 657)), (151, (968, 599)),
            (152, (757, 565)), (154, (534, 561)), (156, tr.BACK), (158, tr.BACK),
            (163, (354, 134)), (165, (671, 281)), (168, (1020, 657)), (169, (968, 599)),
            (170, (757, 565)), (172, (534, 561)), (174, tr.BACK), (176, tr.BACK),
            (183, (896, 127)), (185, (366, 281)), (190, tr.BACK), (198, tr.BACK),
            (203, (1094, 370)), (205, (780, 281)), (210, (1020, 657)), (211, (968, 599)),
            (212, (757, 565)), (214, (534, 561)), (215, tr.BACK), (217, tr.BACK),
            (220, None),
        ])

        def frame(index):
            return decode(next(ARCHIVE.glob(f"2026.04.13-23*_{400000000+index}.jpg")))

        index, expected = next(steps)
        a = frame(index)

        def wait(*rules, **kw):
            active = [rule for rule in rules if r.has(a, rule)]
            self.assertEqual(len(active), 1, (index, rules, active))
            return active[0], a

        def send(rule, ref, xy, *, effect=None, **kw):
            nonlocal index, expected, a
            self.assertTrue(r.has(a, rule))
            self.assertIs(ref, a)
            self.assertEqual(xy, expected, index)
            self.assertEqual(bool(effect), rule == "tr_confirm")
            if effect:
                self.assertIn(effect, self.p.data["observations"])
            self.p.mark(rule, effect, 2)
            index, expected = next(steps)
            a = frame(index)

        # April captured the header before the sentence had loaded. Exercise
        # that negative case, then supply the two reads for the next frame.
        self.assertIsNone(tr._confirm_two(r, frame(152)))
        original = r.read

        def read(a, roi, **kw):
            if roi == tr.PROMPT:
                return "クエストを2回スキップしますか？"
            if roi == tr.REPEATS:
                return "2回"
            return original(a, roi, **kw)

        r.wait, r.send, r.read = wait, send, read
        tr.train(r)
        self.assertEqual(index, 220)
        self.assertTrue(tr.match("tr_hub", a))
        self.assertTrue(tr.match("tr_short", frame(195)))
        self.assertFalse(tr.match("tr_prep", frame(195)))
        self.assertEqual(self.p.data["observations"]["train:limit"]["skipped"], "insufficient")
        self.assertEqual([x["after"] for x in self.p.data["verified"].values()], [874, 514, 235])
        self.assertIsNone(self.p.effect)
        self.assertEqual(r.device.ctrl.clicks, [])


if __name__ == "__main__":
    unittest.main()
