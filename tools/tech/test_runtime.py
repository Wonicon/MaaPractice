"""Exercise real page detection at wait/dispatch boundaries, without desktop input."""
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import Mock, patch

import cv2
from progress import Progress
import tech_runtime as rt
from tech_tasks import Daily


def frame(name):
    return cv2.imread(str(rt.OUT / (name+".png")))


class SaleRecheck(TestCase):
    def setUp(self):
        self.r = Daily.__new__(Daily)
        self.r.device = Mock(client_size=rt.SIZE, client_point=lambda xy: xy)
        self.r.has = lambda frame, rule: rule in frame
        self.r.overlay = lambda frame: "sale tap_close" if "tap_close" in frame else None
        for name in ("check_job", "check_cancel", "log", "gui"):
            self.enterContext(patch.object(rt, name))
        rt.gui.GetClientRect.return_value = (0, 0, *rt.SIZE)
        self.enterContext(patch.object(rt, "legacy_input", return_value=nullcontext(Mock())))

    def close(self, *frames):
        self.r.device.capture.side_effect = frames
        self.r._click("sale tap_close", "sale tap_close", (640, 676), (), None, True, popup=True)

    def test_wait_for_close_prompt(self):
        self.close("sale", "sale tap_close")
        self.r.device.ctrl.post_click.assert_called_once_with(640, 676)

    def test_stop_if_banner_disappears(self):
        with self.assertRaises(rt.Interrupted):
            self.close("sale", "home")
        self.r.device.ctrl.post_click.assert_not_called()


@skipUnless(all((rt.OUT / (n+".png")).exists()
                for n in ("rank", "rank_after", "login3", "login4", "network", "login5")),
            "local Tech captures unavailable")
class Transitions(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Progress(tmp.name, steps=rt.STEPS)
        self.p.start(["reinforce"])
        self.r = Daily.__new__(Daily)
        self.r.device = Mock(client_size=rt.SIZE, client_point=lambda xy: xy)
        self.r.device.target.created = "session"
        self.r.progress = self.p
        self.r.last_popup = None
        self.r.popup_hits = 0
        self.clicks = []
        self.r.device.ctrl.post_click.side_effect = lambda x,y: self.clicks.append((x,y))
        for name in ("check_job", "check_cancel", "log", "gui"):
            self.enterContext(patch.object(rt, name))
        self.enterContext(patch.object(rt.time, "sleep"))
        rt.gui.GetClientRect.return_value = (0, 0, *rt.SIZE)
        self.enterContext(patch.object(rt, "legacy_input",
                                      side_effect=lambda *args, **kw: nullcontext(Mock(submitted=False))))

    def play(self, *names):
        self.r.device.capture.side_effect = [frame(n) for n in names]

    def test_covered_result_and_sale_do_not_consume_pending(self):
        self.p.mark("tr_confirm", "train:level", "session")
        self.play("rank", "rank", "login3", "login3", "rank_after")
        self.assertEqual(self.r.wait("tr_result")[0], "tr_result")
        self.assertEqual(self.clicks, [(600, 646), (640, 676)])
        self.assertEqual(self.p.effect, "train:level")
        self.assertEqual(self.p.data["last_ui"], "tr_confirm")

    def test_no_click_when_popup_disappears_during_mouse_wait(self):
        self.play("rank", "login4", "login4")
        self.r.wait("home")
        self.assertEqual(self.clicks, [])

    def test_late_sale_restores_original_rule_without_double_submit(self):
        self.play("login3", "login3", "login3", "login4", "login4")
        self.r.send("home shop_btn", frame("login4"), (1095, 667), effect="once")
        self.assertEqual(self.clicks, [(640, 676), (1095, 667)])
        self.assertEqual(self.p.effect, "once")

    def test_ordinary_banner_does_not_trigger(self):
        self.assertIsNone(self.r.overlay(frame("login4")))
        self.assertIsNone(self.r.overlay(frame("rank_after")))

    def test_network_takes_precedence_over_loading(self):
        for n in ("network", "login5"):
            self.play(n)
            with self.assertRaises(rt.WaitExpired):
                self.r.wait("home")
        self.assertEqual(self.clicks, [])

    def test_expired_rule_is_not_replaced_by_similar_frame(self):
        self.play("login4", "login4", "login4", "login4", "login4")
        with self.assertRaises(rt.Stop):
            self.r.send("tr_result", frame("rank_after"), (534, 561), effect="once")
        self.assertIsNone(self.p.pending)
        self.assertEqual(self.clicks, [])


if __name__ == "__main__":
    main()
