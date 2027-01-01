"""Test the Edge adapter without opening windows or sending real input."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

import legacy
import pwa
from tech_runtime import Stop


class Mapping(TestCase):
    def test_raw_crop_and_click_share_origin(self):
        raw = np.zeros((800, 1400, 3), np.uint8)
        raw[48, 0] = 35
        raw[767, 1279] = 41
        a = pwa.canvas(raw, (1400, 800))
        self.assertEqual(a.shape, (720, 1280, 3))
        for xy, value in [((0, 0), 35), ((1279, 719), 41)]:
            x, y = pwa.PwaDevice.client_point(xy)
            self.assertEqual(raw[y, x, 0], value)
            self.assertEqual(a[xy[1], xy[0], 0], value)
        self.assertFalse(np.shares_memory(a, raw))

    def test_wrong_size_or_click_rejected(self):
        raw = np.zeros((767, 1280, 3), np.uint8)
        for size in [(1280, 767), (1280, 768)]:
            with self.assertRaises(Stop):
                pwa.canvas(raw, size)
        for xy in [(-1, 0), (0, 720), (1280, 32)]:
            with self.assertRaises(Stop):
                pwa.PwaDevice.client_point(xy)

    @patch.object(legacy, "gui")
    def test_only_own_render_widget(self, gui):
        gui.WindowFromPoint.return_value = 12
        gui.GetClassName.side_effect = {11: "Chrome_WidgetWin_1",
                                        12: "Chrome_RenderWidgetHostHWND"}.__getitem__
        for child in [True, False]:
            gui.IsChild.return_value = child
            self.assertEqual(legacy.over_window(11, (1, 1)), child)
        gui.IsChild.return_value = True
        gui.GetClassName.side_effect = None
        gui.GetClassName.return_value = "Other"
        self.assertFalse(legacy.over_window(11, (1, 1)))


class Accounts(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "local.json"
        self.accounts = [pwa.Account(str(i), f"title{i}", f"{i}.lnk") for i in (7, 9)]
        self.enterContext(patch.object(pwa.rt, "OUT", self.root))
        self.enterContext(patch.object(pwa, "u"))
        self.enterContext(patch.object(pwa, "log"))
        self.args = SimpleNamespace(event=False, profile=None, restarts=1)

    @patch.object(pwa.Account, "validate")
    def test_optional_config(self, validate):
        self.assertEqual(pwa.accounts(self.path), [])
        self.path.write_text(json.dumps([vars(a) for a in self.accounts]), "utf8")
        self.assertEqual(pwa.accounts(self.path), self.accounts)
        self.path.write_text(json.dumps([vars(self.accounts[0])]*2), "utf8")
        with self.assertRaises(Stop):
            pwa.accounts(self.path)

    @patch.object(pwa, "windows", return_value=[11])
    @patch.object(pwa, "gui")
    def test_no_close_or_launch_for_another_account(self, gui, windows):
        gui.GetWindowText.return_value = "other"
        with patch.object(pwa.os, "startfile") as launch:
            with self.assertRaises(Stop):
                pwa.connect(self.accounts[0], False)
            launch.assert_not_called()
        with self.assertRaises(Stop):
            pwa.Window(self.accounts[0], 11, 100, 123).close()
        gui.PostMessage.assert_not_called()

    def batch(self, accounts, *, fail=False):
        self.calls = []

        def connect(account, resume):
            self.calls.append(("open", account.profile))
            return account

        def run(progress, account, **kwargs):
            self.assertEqual(progress.path.parent, self.root / "pwa" / account.profile)
            self.assertEqual(progress.queue, list(pwa.rt.STEPS) + (["event"] if self.args.event else []))
            self.assertTrue(progress.data["close_game"])

            def close():
                self.calls.append(("close", account.profile))
                if fail:
                    raise Stop("still open")

            return Mock(close_game=close)

        with patch.object(pwa, "accounts", return_value=accounts), patch.object(pwa, "connect", connect):
            pwa.execute(self.args, run, Mock())
        self.assertEqual(pwa.rt.OUT, self.root)

    def test_not_configured(self):
        self.batch([])
        self.assertEqual(self.calls, [])

    def test_serial_daily(self):
        self.batch(self.accounts)
        self.assertEqual(self.calls, [("open", "7"), ("close", "7"), ("open", "9"), ("close", "9")])

    def test_explicit_event_one_profile(self):
        self.args.profile = "9"
        self.args.event = True
        self.batch(self.accounts)
        self.assertEqual(self.calls, [("open", "9"), ("close", "9")])

    def test_close_failure_stops_batch(self):
        with self.assertRaises(RuntimeError):
            self.batch(self.accounts, fail=True)
        self.assertEqual(self.calls, [("open", "7"), ("close", "7")])
        self.assertEqual(pwa.rt.OUT, self.root)
