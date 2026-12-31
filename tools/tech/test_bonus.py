"""Login bonus guard checks with mocked text and a local OCR replay."""
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

import bonus
from device import check_job
from replay import Replay
from tech_runtime import OUT, Runner

DAY = ("1日目", (140, 398, 64, 22), .97)
SECOND = ("2日目", (259, 398, 64, 22), .97)
HEADER = ("ログインボーナス", (385, 122, 220, 32), .96)
REWARD = ("アイテムを獲得しました。", (455, 181, 327, 30), .97)
EXPIRED = ("使用期限が切れたアイテムがあります", (401, 214, 415, 31), .98)
OK = ("OK", (645, 517, 35, 20), .99)


def frame_with_text(lines, ok_x=None):
    # Synthetic high-contrast bars stand in for the OCR glyphs. No generated
    # image is used as evidence for the actual in-game dialog layout.
    a = np.zeros((720, 1280, 3), np.uint8)
    for _, (x, y, w, h), _ in lines:
        a[y:y+h, x:x+w:2] = 255
    if ok_x is not None:
        template = bonus._ok_template()
        h, w = template.shape[:2]
        a[503:503+h, ok_x:ok_x+w] = template
    return a


class LoginBonusTests(unittest.TestCase):
    def check(self, lines, expected=None, ok_x=None):
        r = Mock()
        r.overlay.return_value = None
        image = frame_with_text(lines, ok_x)

        def send(rule, ref, xy, *, extra):
            self.assertEqual((rule, xy), expected)
            self.assertTrue(bonus.match(rule, ref))
            self.assertFalse(bonus.match("bonus_different", ref))
            changed = ref.copy()
            x, y, w, h = extra[-1]
            changed[y:y+h, x:x+w] = 0
            self.assertFalse(bonus.match(rule, changed))
            if ok_x:
                changed = ref.copy()
                changed[508:545, 380:526] = 255
                self.assertFalse(bonus.match(rule, changed))

        r.send.side_effect = send
        with patch.object(bonus, "_lines", return_value=lines):
            self.assertEqual(bonus.dismiss(r, image), expected is not None)
        self.assertEqual(r.send.call_count, int(expected is not None))
        if expected:
            self.assertFalse(bonus.match(expected[0], image))

    def test_calendar_needs_header_or_multiple_days(self):
        self.check([DAY])
        self.check([DAY, DAY])
        self.check([DAY, HEADER], ("bonus_day", (172, 409)))
        self.check([DAY, SECOND], ("bonus_day", (172, 409)))

    def test_seasonal_calendar_dialogue_and_merged_receipt(self):
        lines = [
            ("GET REWARD", (288, 52, 708, 96), .99),
            ("特別ログイアイテムを獲得しました", (261, 189, 524, 82), .96),
            ("TAP TO NEXT", (536, 667, 206, 26), .99),
            ("ん?お礼なんていいって", (993, 543, 183, 19), .85),
        ]
        image = frame_with_text(lines, None)
        self.assertEqual(bonus._choose(image, lines)[0], "bonus_tap")
        self.assertIsNone(bonus._choose(image, lines[:2] + lines[3:]))
        daily = lines[:3] + [("元手にこれ、使って?", (961, 543, 161, 18), .81)]
        self.assertEqual(bonus._choose(image, daily)[0], "bonus_tap")
        self.assertIsNone(bonus._choose(image, daily[:2] + daily[3:]))
        self.assertIsNone(bonus._choose(image, daily + [("購入", (961, 543, 161, 18), .99)]))
        for text in ("購入", "確認", "消費しますか?", "別の質問?"):
            self.assertIsNone(bonus._choose(image, lines + [(text, lines[-1][1], .97)]))

    def test_reward_text_without_button(self):
        self.check([REWARD], ("bonus_reward", (618, 196)))
        self.check([(REWARD[0], (456, 431, 260, 31), .97)])
        self.check([("獲得しました", REWARD[1], .95)])

    def test_expired_requires_completed_expiration_and_single_ok(self):
        self.check([EXPIRED, OK], ("bonus_expired", (637, 527)), 549)
        self.check([EXPIRED, OK])
        self.check([EXPIRED, OK], ok_x=661)
        self.check([EXPIRED], ok_x=549)
        self.check([("アイテムの期限が切れます", EXPIRED[1], .99), OK], ok_x=549)

    def test_paid_or_confirmation_content_blocks_all_branches(self):
        for text in ("購入する", "キャンセル", "ＤＭＭポイント", "有償", "削除しますか？"):
            risk = (text, (478, 556, 130, 26), .74)
            self.check([DAY, SECOND, risk])
            self.check([EXPIRED, OK, risk], ok_x=549)
            self.check([REWARD, risk])

    def test_winter_login_question(self):
        days = [(f"{i}日目", (90 + i * 125, 332, 50, 24), .99) for i in range(1, 6)]
        lines = days + [("寒くはない?", (961, 495, 99, 22), .95)]
        image = frame_with_text(lines)
        self.assertEqual(bonus._choose(image, lines)[0], "bonus_day")
        self.assertIsNone(bonus._choose(image, lines[2:]))
        self.assertIsNone(bonus._choose(image, days + [("寒くはない?", (461, 495, 99, 22), .95)]))

    def test_overlay_precedes_ocr(self):
        r = Mock()
        r.overlay.return_value = "sale tap_close"
        self.assertFalse(bonus.dismiss(r, frame_with_text([DAY, HEADER])))
        r.tasker.post_recognition.assert_not_called()
        r.send.assert_not_called()

    @unittest.skipUnless(all((OUT / f"{n}.png").exists()
                             for n in ("exp_ok_old", "goods_daily", "trace_tr_confirm")),
                         "local Tech receipt and control frames unavailable")
    def test_real_ocr_on_shared_item_receipt_and_negative_controls(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            Tasker.set_log_dir(tmp)
            Tasker.set_stdout_level(LoggingLevelEnum.Error)
            ctrl = Replay()
            ctrl.before = ctrl.after = frame_with_text([])
            check_job(ctrl.post_connection())
            r = Runner(SimpleNamespace(ctrl=ctrl), None)
            r.send = Mock()
            for name in ("goods_daily", "trace_tr_confirm", "exp_ok_old"):
                image = cv2.imread(str(OUT / (name + ".png")))
                self.assertEqual(bonus.dismiss(r, image), name == "exp_ok_old")
            r.send.assert_called_once()
            self.assertEqual(r.send.call_args.args[0], "bonus_reward")
            self.assertEqual(ctrl.clicks, [])


if __name__ == "__main__":
    unittest.main()
