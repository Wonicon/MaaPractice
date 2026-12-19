"""Exercise the regular front end's training graph with MaaFW and offline frames."""
from tempfile import TemporaryDirectory
import time
import unittest

from maa.define import LoggingLevelEnum
from maa.pipeline import JAnd
from maa.resource import Resource
from maa.tasker import Tasker

from device import ROOT, check_job
from test_pipeline import Frames, INTERRUPTS, LOCAL, NODES, RANK, SALE, TECH, blank, read

MAP, ADD, SKIP, OK = "选择通过的任务", "增加次数", "点击强化跳过", "确认强化跳过"
RECEIPT, SHORT, BACK, EXIT, HUB = ("取消强化结果弹窗", "入场券不足", "取消出击窗口",
                                  "点击返回", "确认强化任务主页")
CAPTURES = ("trace_tr_map_level", "map_check2", "level2", "level_confirm",
            "trace_tr_result", "trace_tr_prep", "trace_tr_hub_quest_back")
OLD_SHORT = ROOT.parent / ("MaaPractice/resource/debug/vision/"
                           "2026.04.13-23.20.02.119_入场券不足_400000195.jpg")


class Graph(unittest.TestCase):
    def test_no_submission_loops(self):
        for key, after in ((MAP, [SKIP, ADD, MAP]), (ADD, [SKIP]), (SKIP, [SHORT, OK]),
                           (OK, [RECEIPT, SHORT])):
            self.assertEqual(NODES[key]["next"], INTERRUPTS + after)
            self.assertEqual(NODES[key].get("repeat", 1), 1)
        for key, expected in ((ADD, (1052, 670)), (SKIP, (1000, 612)), (OK, (757, 565)),
                              (SHORT, (640, 493)), (RECEIPT, (534, 561))):
            self.assertEqual(NODES[key]["action"]["param"]["target"], [*expected, 1, 1])


@unittest.skipUnless(all((LOCAL / f"{name}.png").is_file() for name in CAPTURES),
                     "current Techcronoss captures unavailable")
class Playback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        Tasker.set_log_dir(folder.name)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        cls.ctrl = Frames()
        cls.ctrl.frames = [blank()]
        check_job(cls.ctrl.post_connection())
        resource = Resource()
        resource.use_cpu()
        for bundle in (ROOT / "resource", TECH):
            check_job(resource.post_bundle(bundle))
        cls.tasker = Tasker()
        if not cls.tasker.bind(resource, cls.ctrl):
            raise RuntimeError("Cannot bind training replay")
        (cls.map, cls.one, cls.two, cls.dialog, cls.result, cls.prep, cls.hub) = [
            read(LOCAL / f"{name}.png") for name in CAPTURES]

    def hit(self, key, image):
        job = self.tasker.post_recognition("And", JAnd(all_of=[key]), image).wait()
        try:
            return job.get().nodes[0].recognition.hit
        finally:
            self.tasker.clear_cache()

    def play(self, frames, *, success=True):
        self.ctrl.frames = frames
        self.ctrl.clicks.clear()
        # Use real recognizers, action targets, order, JumpBack and exit edges.
        overrides = {key: dict(post_delay=0, post_wait_freezes=0, timeout=1300)
                     for key in (MAP, ADD, SKIP, OK, RECEIPT, SHORT, BACK, EXIT, HUB, SALE, RANK)}
        job = self.tasker.post_task(MAP, overrides)
        try:
            deadline = time.monotonic() + 10
            while not job.done:
                if time.monotonic() > deadline:
                    self.fail("Training replay did not terminate")
                time.sleep(.02)
            self.assertEqual(job.succeeded, success)
            self.assertTrue(758 <= self.ctrl.clicks[0][0] < 801)
            return [n.name for n in job.get().nodes], self.ctrl.clicks[1:]
        finally:
            if not job.done:
                self.tasker.post_stop().wait()
            self.tasker.clear_cache()

    def test_single_increment_and_exactly_one_submission(self):
        nodes, clicks = self.play([self.map, self.one, self.two, self.dialog, self.result,
                                   self.prep, self.map, self.hub])
        self.assertEqual(nodes, [MAP, ADD, SKIP, OK, RECEIPT, BACK, EXIT, HUB])
        self.assertEqual(clicks, [(1052, 670), (1000, 612), (757, 565), (534, 561),
                                  (58, 647), (58, 647)])

    def test_already_two_skips_addition(self):
        nodes, clicks = self.play([self.map, self.two, self.dialog, self.result,
                                   self.prep, self.map, self.hub])
        self.assertEqual(nodes, [MAP, SKIP, OK, RECEIPT, BACK, EXIT, HUB])
        self.assertEqual(clicks[:2], [(1000, 612), (757, 565)])

    def test_stale_pages_do_not_repeat(self):
        for frames, expected in (([self.map, self.one], [(1052, 670)]),
                                 ([self.map, self.two], [(1000, 612)]),
                                 ([self.map, self.two, self.dialog], [(1000, 612), (757, 565)])):
            with self.subTest(expected=expected):
                _, clicks = self.play(frames, success=False)
                self.assertEqual(clicks, expected)

    def test_guard_rejects_unclear_counts_and_missing_controls(self):
        for a, node in ((self.one, ADD), (self.two, SKIP), (self.prep, SKIP)):
            self.assertTrue(self.hit(node, a))
            self.assertFalse(self.hit(ADD if node == SKIP else SKIP, a))
            for x, y, w, h in ((972, 551, 55, 22), (1038, 657, 28, 26), (933, 657, 28, 26)):
                missing = a.copy()
                missing[y:y+h, x:x+w] = 0
                self.assertFalse(self.hit(node, missing))
        empty = self.dialog.copy()
        empty[326:365, 454:824] = 255
        for a in (empty, self.one, self.two, self.result):
            self.assertFalse(self.hit(OK, a))

    @unittest.skipUnless(OLD_SHORT.is_file(), "ticket shortage capture unavailable")
    def test_insufficient_tickets(self):
        short = read(OLD_SHORT)[:720, :1280].copy()
        nodes, clicks = self.play([self.map, self.two, short, self.prep, self.map, self.hub])
        self.assertEqual(nodes, [MAP, SKIP, SHORT, BACK, EXIT, HUB])
        self.assertEqual(clicks, [(1000, 612), (640, 493), (58, 647), (58, 647)])

    @unittest.skipUnless((LOCAL / "login3.png").is_file() and (LOCAL / "rank.png").is_file(),
                         "global popup captures unavailable")
    def test_interrupts_keep_current_step(self):
        nodes, clicks = self.play([self.map, self.one, read(LOCAL / "login3.png"), self.two,
                                   self.dialog, read(LOCAL / "rank.png"), self.result,
                                   self.prep, self.map, self.hub])
        self.assertEqual(nodes, [MAP, ADD, SALE, SKIP, OK, RANK, RECEIPT, BACK, EXIT, HUB])
        self.assertEqual(clicks[:5], [(1052, 670), (640, 676), (1000, 612), (757, 565), (600, 646)])


if __name__ == "__main__":
    unittest.main()
