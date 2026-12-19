"""Offline MaaFW playback of the two global Techcronoss pipeline interrupts."""
import json
import unittest

import cv2
import numpy as np
from maa.define import LoggingLevelEnum
from maa.pipeline import JAnd
from maa.resource import Resource
from maa.tasker import Tasker

from device import ROOT, check_job
from replay import Replay

TECH = ROOT / "resource_tech"
LOCAL = ROOT / "debug/tech"
SALE, RANK = "CloseFlashSale", "CloseRankUp"
INTERRUPTS = ["[JumpBack]" + name for name in (SALE, RANK)]
SALE_XY, RANK_XY = (640, 676), (600, 646)
ENTRIES = [item["entry"] for item in json.loads(
    (ROOT / "interface_tech.json").read_text(encoding="utf8"))["task"]]
NODES = {}
for path in (TECH / "pipeline").glob("*.json"):
    NODES.update(json.loads(path.read_text(encoding="utf8")))


def read(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def blank():
    return np.full((720, 1280, 3), 55, dtype=np.uint8)


def fixture(*parts):
    """Small public UI fragments suffice when the private replay frames are absent."""
    frame = blank()
    for name, x, y in parts:
        template = read(TECH / "image" / name)
        h, w = template.shape[:2]
        frame[y:y+h, x:x+w] = template
    return frame


class Frames(Replay):
    def screencap(self):
        # Every accepted click advances one frame. No Win32 controller is used.
        return self.frames[min(len(self.clicks), len(self.frames)-1)]


class InterruptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Tasker.set_log_dir("")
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
            raise RuntimeError("MaaFW replay could not bind the Techcronoss bundle")
        cls.sale_parts = (("flash_sale.png", 519, 85), ("tech_sale_tap_close.png", 543, 663))
        cls.rank_parts = (("tech_rank_up.png", 385, 268), ("tech_player_rank.png", 343, 461))
        sale, rank = LOCAL / "login3.png", LOCAL / "rank.png"
        cls.sale = read(sale) if sale.is_file() else fixture(*cls.sale_parts)
        cls.rank = read(rank) if rank.is_file() else fixture(*cls.rank_parts)

    def test_global_priority_and_terminal_nodes(self):
        self.assertEqual(len(ENTRIES), 9)
        for name in ENTRIES:
            self.assertNotIn("action", NODES[name])
            self.assertNotIn("recognition", NODES[name])
            self.assertTrue(NODES[name]["next"])
        for name, node in NODES.items():
            candidates = node.get("next", [])
            if candidates:
                self.assertEqual(candidates[:2], INTERRUPTS, name)
                self.assertTrue(candidates[2:], name)
                for target in candidates[2:]:
                    self.assertNotIn(target.removeprefix("[JumpBack]"), (SALE, RANK), name)
            if node.get("action", {}).get("type") == "StopTask" or name in (SALE, RANK):
                self.assertFalse(candidates, name)
        self.assertEqual(NODES["ConfirmHome"]["max_hit"], 4)

    def hit(self, name, frame):
        job = self.tasker.post_recognition("And", JAnd(all_of=[name]), frame).wait()
        try:
            return job.get().nodes[0].recognition.hit
        finally:
            self.tasker.clear_cache()

    def test_two_independent_signals_required(self):
        for name, parts in ((SALE, self.sale_parts), (RANK, self.rank_parts)):
            self.assertTrue(self.hit(name, fixture(*parts)), name)
            for part in parts:
                self.assertFalse(self.hit(name, fixture(part)), part[0])

    @unittest.skipUnless((LOCAL / "login3.png").is_file() and (LOCAL / "rank.png").is_file(),
                         "local Techcronoss replay frames unavailable")
    def test_measured_frames_and_lookalikes(self):
        for name, frame in ((SALE, self.sale), (RANK, self.rank)):
            for candidate in (SALE, RANK):
                self.assertEqual(self.hit(candidate, frame), name == candidate)
        # TAP TO START resembles TAP TO CLOSE. A reward receipt also shows RANK.
        for sample in ("login6", "rank_after", "goods_daily", "shop_top", "exp_ready"):
            path = LOCAL / (sample + ".png")
            if path.is_file():
                frame = read(path)
                for name in (SALE, RANK):
                    self.assertFalse(self.hit(name, frame), (name, sample))

    def play(self, entry, frames, overrides):
        self.ctrl.frames = frames
        self.ctrl.clicks.clear()
        overrides.update({SALE: {"post_delay": 0}, RANK: {"post_delay": 0}})
        job = self.tasker.post_task(entry, overrides)
        try:
            return [node.name for node in check_job(job, timeout=5).get().nodes]
        finally:
            if not job.done:
                self.tasker.post_stop().wait()
            self.tasker.clear_cache()

    def test_each_entry_clears_both_popups_before_its_first_action(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry):
                first = NODES[entry]["next"][2].removeprefix("[JumpBack]")
                # End at the first business node, including the endless raid.
                trace = self.play(entry, [self.sale, self.rank, blank()], {
                    entry: {"post_delay": 0},
                    first: {"recognition": {"type": "DirectHit"}, "action": {"type": "StopTask"},
                            "next": [], "pre_delay": 0, "post_delay": 0},
                })
                self.assertEqual(trace, [entry, SALE, RANK, first])
                self.assertEqual(self.ctrl.clicks, [SALE_XY, RANK_XY])

    def test_nested_jumpback_does_not_replay_actions_or_reset_max_hit(self):
        # Keep the real hub, nested JumpBack edges and per-course max_hit values.
        # Replace unrelated page matches with deterministic markers for this trace.
        def marker(x, leaf=True):
            node = {"recognition": {"type": "DirectHit"}, "pre_delay": 0, "post_delay": 0,
                    "action": {"type": "Click", "param": {"target": [x, 200, 1, 1]}}}
            if leaf:
                node["next"] = []
            return node

        frames = [blank(), self.sale, self.rank, self.sale, blank(), self.rank, blank(), blank()]
        trace = self.play("强化任务中转", frames, {
            "强化任务中转": {"recognition": {"type": "DirectHit"}, "post_delay": 0},
            "点击等级": marker(100, leaf=False), "选择通过的任务": marker(200),
            "点击好感": marker(300), "强化返回主页": marker(400),
            "点击上限解放": {"enabled": False}, "点击技能": {"enabled": False},
        })
        self.assertEqual(trace, ["强化任务中转", "点击等级", SALE, RANK, SALE, "选择通过的任务",
                                 RANK, "点击好感", "强化返回主页"])
        self.assertEqual(self.ctrl.clicks, [(100, 200), SALE_XY, RANK_XY, SALE_XY, (200, 200),
                                           RANK_XY, (300, 200), (400, 200)])


if __name__ == "__main__":
    unittest.main()
