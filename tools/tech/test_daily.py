"""Replay the actual December screens. A simulated controller accepts only listed clicks."""
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main, skipUnless
from unittest.mock import Mock, patch

import cv2
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

from device import check_job
from progress import Progress
from replay import Replay
import tech_runtime as rt
from tech_tasks import Daily, LOGIN, template


class NewsButtons(TestCase):
    def test_enabled_buttons_only(self):
        import numpy as np

        runner = Daily.__new__(Daily)
        for name in ("news_next", "news_close"):
            img, _, (x, y) = LOGIN[name]
            button = template(img)
            h, w = button.shape[:2]
            for level in (185, 255):
                with self.subTest(name=name, level=level):
                    frame = np.full((720, 1280, 3), level, np.uint8)
                    frame[y-12:y-12+h, x-55:x-55+w] = cv2.convertScaleAbs(
                        button, alpha=level / 255)
                    self.assertEqual(runner.match(frame, name), level == 255)
            self.assertFalse(runner.match(np.full_like(frame, 255), name))


@skipUnless((rt.OUT/"week_after.png").is_file(), "local daily run unavailable")
class DailyReplay(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        Tasker.set_log_dir(tmp.name)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        self.p = Progress(tmp.name, steps=rt.STEPS)
        self.ctrl = Replay()
        self.ctrl.before = self.ctrl.after = self.image("login4")
        check_job(self.ctrl.post_connection())
        d = SimpleNamespace(ctrl=self.ctrl, target=SimpleNamespace(created="session"),
                            h=1, capture=self.capture, guard=Mock())
        self.r = Daily(d, self.p)
        self.enterContext(patch.object(rt, "check_cancel"))
        self.enterContext(patch.object(rt, "log"))
        self.enterContext(patch("stone.log"))
        self.enterContext(patch("raid.log"))
        self.enterContext(patch("tech_tasks.log"))
        self.enterContext(patch.object(rt, "gui"))
        rt.gui.GetClientRect.return_value = (0, 0, *rt.SIZE)
        self.enterContext(patch.object(rt, "legacy_input",
                                      side_effect=lambda *a, **kw: nullcontext(Mock(submitted=False))))
        # The controller repeats a still frame. Advance the simulated clock so
        # a required quiet interval can elapse without dropping the frame cap.
        self.now = 0.
        clock = self.enterContext(patch.object(rt, "time"))
        clock.monotonic.side_effect = lambda: self.now
        clock.sleep.side_effect = self.elapse
        self.enterContext(patch("tech_tasks.time", clock))
        self.enterContext(patch("raid.time", clock))
        self.enterContext(patch("stone.time", clock))
        self.real_overlay = self.r.overlay
        self.r.overlay = self.overlay
        self.enterContext(patch.object(self.ctrl, "post_click", side_effect=self.click))
        self.enterContext(patch.dict(rt.os.environ, TECH_TRACE="0"))

    def elapse(self, seconds):
        self.now += seconds

    def overlay(self, image):
        top = self.real_overlay(image)
        # The saved expedition receipt contains a temporary mission banner.
        # Model its departure without changing the page or expected clicks.
        if self.name == "trace_slot1_exp_home" and top == "toast" and self.frames > 2:
            return None
        return top

    def image(self, name):
        a = cv2.imread(str(rt.OUT / (name+".png")))
        self.assertIsNotNone(a, name)
        return a

    def capture(self):
        self.frames += 1
        self.assertLess(self.frames, 16, f"Stuck on {self.name}")
        return self.a

    def advance(self):
        self.name, self.xy = next(self.timeline)
        self.a = self.image(self.name)
        self.frames = 0

    def click(self, x, y):
        self.assertEqual((x, y), self.xy, self.name)
        self.advance()
        return SimpleNamespace(done=True, succeeded=True)

    def play(self, step, events, *, new=True):
        if new:
            self.p.start([step])
        self.timeline = iter(events)
        self.advance()
        self.r.lobby()
        getattr(self.r, step)()
        self.r.wait("home")
        self.assertIsNone(self.xy)
        self.assertIsNone(self.p.effect)
        self.p.finish()

    def test_lobby_shop(self):
        self.play("stone", [
            ("title", (640, 551)), ("login3", (640, 676)), ("login4", (1095, 667)),
            ("shop_top", (292, 466)), ("goods", (145, 328)), ("goods_daily", (1222, 103)),
            ("shop_top", (172, 665)), ("login4", None)])
        self.assertIn("skipped", self.p.data["completed"][0]["observations"]["free_stone"])

    def test_raid_disconnect_then_recover(self):
        self.p.start(["raid"])
        with self.assertRaises(rt.WaitExpired):
            self.play("raid", [
                ("login4", (724, 668)), ("trace_raid_icon_quest_back", (1158, 54)),
                ("raid_flower", (216, 381)), ("raid85", (1157, 571)),
                ("raid_challenge", (1179, 622)), ("result2", None)], new=False)
        self.assertEqual(self.p.effect, "raid")
        self.r.device.target.created = "new_session"
        self.play("raid", [
            ("login4", (724, 668)), ("trace_raid_icon_quest_back", (1158, 54)),
            ("trace_raid_ticket_raid_house_raid_challenge", (138, 648)), ("login4", None)], new=False)
        self.assertEqual(self.p.data["completed"][0]["verified"]["raid"]["after"], 458)

    def test_expedition(self):
        self.play("expedition", [
            ("trace_home_town_btn", (372, 666)), ("trace_town_exp_btn", (938, 85)),
            ("exp_screen", (1149, 668)), ("trace_exp_reward_loot_ok", (640, 526)),
            ("trace_again_dispatch", (748, 566)), ("trace_slot1_exp_home", (139, 658)),
            ("login4", None)])

    def test_expedition_in_progress(self):
        self.play("expedition", [
            ("trace_home_town_btn", (372, 666)), ("trace_town_exp_btn", (938, 85)),
            ("trace_slot1_exp_home", (139, 658)), ("login4", None)])

    def replay_claims(self, events):
        # These historic captures cover just the Mission panel. Use a
        # stationary sidebar at its lower limit, never the Windows wheel.
        import mission
        self.p.start(["mission"])
        self.timeline = iter(events)
        self.advance()
        with patch.object(self.r, "scroll"), patch.object(mission, "time"):
            mission.collect(self.r)
        self.assertIsNone(self.xy)
        self.assertIsNone(self.p.effect)
        self.p.finish()

    def test_daily_weekly(self):
        from mission import targets
        weekly = targets(self.image("day_after"))[0]
        self.assertLess(abs(weekly-206), 8)
        self.replay_claims([
            ("mission_day", (1036, 637)), ("day_receipt", (638, 526)),
            ("day_after", (252, weekly)), ("mission_week", (1036, 637)),
            ("week_receipt", (638, 526)), ("week_after", None)])
        self.assertEqual(set(self.p.data["completed"][0]["verified"]),
                         {"mission_batch_0", "mission_batch_1"})

    def test_both_claims_disabled(self):
        self.replay_claims([("week_after", None)])
        self.assertFalse(self.p.data["completed"][0]["verified"])


if __name__ == "__main__":
    main()
