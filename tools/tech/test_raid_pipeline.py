"""Offline checks of the Techcronoss frontend's one-raid pipeline."""
import unittest

import cv2
from maa.define import LoggingLevelEnum
from maa.pipeline import JAnd
from maa.resource import Resource
from maa.tasker import Tasker

from device import ROOT, check_job
from test_pipeline import Frames, LOCAL, NODES, RANK_XY, SALE_XY, TECH, fixture, read

CHALLENGE, MATCH = (1157, 571), (1179, 622)


def local(name):
    path = LOCAL / (name + ".png")
    if not path.is_file():
        raise unittest.SkipTest(f"local frame {name} is missing")
    return read(path)


def reachable(entry):
    seen, queue = set(), [entry]
    while queue:
        name = queue.pop()
        if name not in seen:
            seen.add(name)
            queue.extend(s.removeprefix("[JumpBack]") for s in NODES[name].get("next", ()))
    return seen


class BattleFrames(Frames):
    def screencap(self):
        if self.clicks and self.clicks[-1] == MATCH and self.battle:
            return self.battle.pop(0)
        return super().screencap()


class RaidPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        cls.ctrl = BattleFrames()
        cls.ctrl.frames, cls.ctrl.battle = [fixture()], []
        check_job(cls.ctrl.post_connection())
        resource = Resource()
        resource.use_cpu()
        for bundle in (ROOT / "resource", TECH):
            check_job(resource.post_bundle(bundle))
        cls.tasker = Tasker()
        if not cls.tasker.bind(resource, cls.ctrl):
            raise RuntimeError("MaaFW could not bind the raid replay")

    def hit(self, node, frame):
        job = self.tasker.post_recognition("And", JAnd(all_of=[node]), frame).wait()
        try:
            return job.get().nodes[0].recognition.hit
        finally:
            self.tasker.clear_cache()

    def test_single_and_endless_raid_are_separate(self):
        daily = reachable("E团本")
        self.assertNotIn("RaidAddCost", NODES)
        self.assertTrue(daily.isdisjoint({"RaidBattleAgain", "EndlessRaid"}))
        self.assertIn("RaidBattleAgain", reachable("EndlessRaid"))
        for name in ("RaidClickChallenge", "RaidClickMatch"):
            self.assertIn(name, daily)
            self.assertEqual(NODES[name]["max_hit"], 1)
            for target in NODES[name]["next"]:
                self.assertNotIn(name, reachable(target.removeprefix("[JumpBack]")))

    def test_match_needs_both_the_difficulty_and_an_enabled_quick_button(self):
        frame = fixture(("tech_raid_quick_match.png", 1114, 589))
        frame[222:256, 1120:1219] = 245
        frame[227:250, 1123:1217] = read(TECH / "image/tech_raid_power_85000.png")
        self.assertFalse(self.hit("RaidClickMatch", frame))
        frame[568:588, 1157:1201] = (255, 160, 204)
        self.assertTrue(self.hit("RaidClickMatch", frame))
        frame[222:256, 1120:1219] = 245
        self.assertFalse(self.hit("RaidClickMatch", frame))

    def test_row_presence_alone_never_authorizes_a_challenge(self):
        unselected, selected = local("raid_flower"), local("raid85")
        self.assertTrue(self.hit("RaidSelect85000", unselected))
        self.assertFalse(self.hit("RaidClickChallenge", unselected))
        self.assertTrue(self.hit("RaidClickChallenge", selected))
        for description, box in (("highlight", (55, 293, 390, 8)),
                                 ("wrong power", (925, 162, 95, 33)),
                                 ("four tickets", (1123, 628, 67, 32))):
            x, y, w, h = box
            frame = selected.copy()
            frame[y:y+h, x:x+w] = unselected[y:y+h, x:x+w]
            self.assertFalse(self.hit("RaidClickChallenge", frame), description)

    def test_simulated_ticket_balance(self):
        for value in ("0", "1", "2", "3", "12", ""):
            frame = local("raid85")
            frame[17:49, 900:1024] = 225
            width = cv2.getTextSize(value, cv2.FONT_HERSHEY_SIMPLEX, .78, 2)[0][0]
            cv2.putText(frame, value, (983-width//2, 42), cv2.FONT_HERSHEY_SIMPLEX,
                        .78, (71, 71, 71), 2, cv2.LINE_AA)
            self.assertEqual(self.hit("RaidClickChallenge", frame), value in ("3", "12"), value)
            self.assertEqual(self.hit("RaidLowTicketsHome", frame), value in ("0", "1", "2"), value)

    def test_preparation_rechecks_power_and_rejects_missing_button(self):
        frame = local("raid_challenge")
        self.assertTrue(self.hit("RaidClickMatch", frame))
        wrong = frame.copy()
        wrong[222:255, 1120:1215] = local("raid_flower")[162:195, 925:1020]
        self.assertFalse(self.hit("RaidClickMatch", wrong))
        frame[589:658, 1114:1245] = 0
        self.assertFalse(self.hit("RaidClickMatch", frame))
        self.assertFalse(self.hit("RaidGoHome", local("result2")))

    def test_single_match_with_interrupts_and_a_lingering_preparation_frame(self):
        home, prep = local("login4"), local("raid_challenge")
        # Only the covered result was recorded. Simulate the unobstructed Home
        # icon so this test also verifies the exit edge without another battle.
        result = fixture(("raid_go_home.png", 114, 607))
        self.ctrl.frames = [home, local("trace_raid_icon_quest_back"), local("raid_flower"),
                            local("login3"), local("raid85"), local("rank"), prep, result, home]
        self.ctrl.battle = [prep, local("raid_wait"), local("raid_live")]
        self.ctrl.clicks.clear()
        overrides = {name: {"pre_delay": 0, "post_delay": 10, "timeout": 3500}
                     for name in reachable("E团本")}
        job = self.tasker.post_task("E团本", overrides)
        try:
            trace = [n.name for n in check_job(job, timeout=15).get().nodes]
        finally:
            if not job.done:
                self.tasker.post_stop().wait()
            self.tasker.clear_cache()
        self.assertEqual(trace, ["E团本", "RaidClickQuest", "RaidClickRaid", "RaidSelect85000",
                                 "CloseFlashSale", "RaidConfirm85000", "RaidClickChallenge",
                                 "CloseRankUp", "RaidClickMatch", "RaidRoomWait", "RaidBattleWait",
                                 "RaidGoHome", "确认home"])
        self.assertEqual(self.ctrl.clicks, [(724, 668), (1158, 54), (216, 381), SALE_XY,
                                           CHALLENGE, RANK_XY, MATCH, (142, 640)])


if __name__ == "__main__":
    unittest.main()
