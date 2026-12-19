"""Offline checkout tests. No Win32 controller and no game input."""
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from device import ROOT, check_job
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker
from progress import Progress
from replay import Replay
import stone
from tech_runtime import OUT, Runner, Stop


def blank():
    return np.zeros((720, 1280, 3), np.uint8)


class StoneTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.r = Mock()
        self.r.progress = Progress(folder.name, steps=("stone",))
        self.r.progress.start(["stone"])
        self.r.device.target.created = "now"
        self.r.ack.side_effect = lambda result: self.r.progress.resolve(stone.EFFECT, result)
        self.dialog = blank()
        self.dialog[607:660, 659:844] = stone._template("shop_goods_freeStone_buy")
        self.r.wait.return_value = "fs_confirm", self.dialog
        p = patch.object(stone, "time")
        p.start()
        self.addCleanup(p.stop)

    def test_find_moved_card(self):
        a = blank()
        a[205:452, 625:872] = stone._template("shop_goods_freeStone")
        self.assertEqual(stone.card(a), (625, 205))
        self.assertIsNone(stone.card(blank()))

    def test_extra_digit_before_zero(self):
        self.assertTrue(stone.match("fs_zero", self.dialog))
        self.dialog[642:652, 799:803] = 100
        self.assertFalse(stone.match("fs_zero", self.dialog))

    def test_nonzero_or_unclear_text_never_submits(self):
        checks = [stone.NAME, "無料", "購入", "1/1", "購入確認", stone.NAME, "購入", "0"]
        for index, invalid in enumerate(["別商品", "500", "", "0/1", "", "別商品", "", "500"]):
            with self.subTest(field=index):
                self.r.read.side_effect = checks[:index] + [invalid]
                with self.assertRaises(Stop):
                    stone._buy(self.r, stone.GOODS, blank(), (319, 181))
                self.assertFalse(any(c.kwargs.get("effect") for c in self.r.send.call_args_list))
                self.r.send.reset_mock()

    def test_receipt_must_show_expected_increase(self):
        self.r.read.side_effect = [stone.NAME, "無料", "購入", "1/1", "購入確認",
                                   stone.NAME, "購入", "0", "購入完了", "無償", "530", "530"]
        with self.assertRaises(Stop):
            stone._buy(self.r, stone.GOODS, blank(), (319, 181))
        self.r.ack.assert_not_called()
        self.assertEqual(self.r.send.call_args.kwargs["effect"], stone.EFFECT)

    def test_unconfirmed_checkout_never_repeats(self):
        self.r.progress.mark("fs_confirm", stone.EFFECT, "now")
        with self.assertRaises(Stop):
            stone.stone(self.r)
        self.r.device.target.created = "new"
        stone.stone(self.r)
        self.assertTrue(self.r.progress.done(stone.EFFECT))
        self.assertIn("unconfirmed", self.r.progress.data["observations"][stone.EFFECT])
        self.r.send.assert_not_called()

    @patch("stone.log")
    def test_paid_only_list(self, log):
        self.r.read.return_value = "デイリー"
        self.r.wait.return_value = stone.GOODS, blank()
        stone.stone(self.r)
        self.r.send.assert_called_once()
        self.assertEqual(self.r.send.call_args.args[2], (145, 328))
        self.assertIn("skipped", self.r.progress.data["observations"][stone.EFFECT])
        self.assertEqual(self.r.nav.call_args.args, (stone.STORE, (172, 665), "home"))

    @unittest.skipUnless(all((OUT / name).is_file() for name in ("goods.png", "goods_daily.png")),
                         "local paid-only lists unavailable")
    def test_paid_screens(self):
        r = object.__new__(Runner)
        for name in ("goods", "goods_daily"):
            a = cv2.imread(str(OUT / f"{name}.png"))
            self.assertTrue(r.has(a, stone.GOODS))
            self.assertEqual(r.has(a, stone.DAILY), name == "goods_daily")
            self.assertIsNone(stone.card(a))
            self.assertFalse(r.has(a, "fs_confirm fs_zero"))


ARCHIVE = ROOT.parent / "MaaPractice/resource/debug/vision"


@unittest.skipUnless(ARCHIVE.is_dir(), "local historical Techcronoss screenshots unavailable")
class HistoricalScreens(unittest.TestCase):
    @patch.object(stone, "time")
    def test_real_checkout_ocr(self, clock):
        def frame(p):
            return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)[:720, :1280].copy()

        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            Tasker.set_log_dir(tmp)
            Tasker.set_stdout_level(LoggingLevelEnum.Error)
            ctrl = Replay()
            ctrl.before = ctrl.after = blank()
            check_job(ctrl.post_connection())
            r = Runner(SimpleNamespace(ctrl=ctrl), None)
            for date in ("2026.04.10", "2026.04.12", "2026.04.13"):
                with self.subTest(date=date):
                    item, dialog, receipt = [
                        frame(sorted(ARCHIVE.glob(f"{date}*_FS0{i}*.jpg"))[-1])
                        for i in (3, 4, 5)]
                    self.assertTrue(r.has(dialog, "fs_confirm fs_zero"))
                    self.assertTrue(r.has(receipt, "fs_receipt"))
                    r.wait = Mock(side_effect=lambda page, **kw: (
                        page, dialog if page == "fs_confirm" else receipt))
                    r.send, r.ack, r.nav = Mock(), Mock(), Mock()
                    stone._buy(r, stone.GOODS, item, stone.card(item))
                    self.assertEqual(r.send.call_count, 2)
                    self.assertEqual(r.send.call_args.kwargs["effect"], stone.EFFECT)
                    r.ack.assert_called_once_with("received 10 free stones")
            self.assertEqual(ctrl.clicks, [])


if __name__ == "__main__":
    unittest.main()
