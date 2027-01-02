"""No input. Exercise the two raid submissions and process-change recovery."""
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import Mock, patch

import cv2

from progress import Progress
import raid
from tech_runtime import OUT, Stop
from tech_tasks import Daily


class OneRaid(TestCase):
    def setUp(self):
        self.r = Mock()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = self.r.progress = Progress(tmp.name, steps=("raid",))
        self.p.start(["raid"])
        self.r.device.target.created = "first"
        self.r.ack.side_effect = lambda result: self.p.resolve(self.p.effect, result)
        self.r.wait.return_value = (raid.SELECTED, None)
        self.enterContext(patch("raid.time.sleep"))
        self.enterContext(patch("raid.log"))

    def test_disconnect_after_matching_relogs_before_read_only_check(self):
        def submit(r, power):
            self.p.record("raid", dict(power=power, before=694, cost=3, matching=True))
            self.p.mark("challenge", "raid", "first")
            return True

        with patch("raid.open_list", return_value=85000), \
             patch("raid.challenge", side_effect=submit) as challenge, \
             patch("raid.quick_match") as match, \
             patch("raid.finish_battle", side_effect=raid.Disconnected()), \
             patch("raid.reconcile") as reconcile:
            raid.raid(self.r)
            challenge.assert_called_once()
            match.assert_called_once()
            self.r.send.assert_called_once_with(raid.NETWORK, None, (943, 250))
            self.r.wait.assert_called_with(raid.TITLE, timeout=65)
            self.r.lobby.assert_called_once_with(startup=True)
            reconcile.assert_called_once_with(self.r)
            self.assertEqual(self.p.effect, "raid")

    def test_no_higher_cost_or_wrong_tier(self):
        for wrong in ("120,000", "20", "4"):
            self.r.read.side_effect = ["85,000" if wrong.isdigit() else wrong,
                                       wrong if wrong.isdigit() else "3", "挑戦", "461"]
            with self.assertRaises(Stop):
                raid.challenge(self.r)
        self.r.send.assert_not_called()
        self.assertFalse(self.p.pending)

    def test_beginner_verifies_cost_and_room(self):
        self.r.wait.return_value = (raid.BEGINNER, None)
        self.r.read.side_effect = ["25,000", "1", "挑戦", "420"]*2
        self.assertTrue(raid.challenge(self.r, 25000))
        info = self.p.data["observations"]["raid"]
        self.assertEqual(info, dict(before=420, cost=1, power=25000))
        self.p.mark(raid.BEGINNER, "raid", "first")
        self.r.read.side_effect = ["85,000"]
        with self.assertRaises(Stop):
            raid.quick_match(self.r)
        self.assertNotIn("matching", info)
        self.r.read.side_effect = ["25,000", "クイック", "マッチ"]
        raid.quick_match(self.r)
        self.assertTrue(self.p.data["observations"]["raid"]["matching"])

    def test_locked_next_tier_after_beginner_clear(self):
        self.r.nav.return_value = raid.LIST, None
        self.r.wait.return_value = raid.INTERMEDIATE, None
        self.r.read.side_effect = ["50,000"] + ["50,000", "2", "挑戦", "419"]*2
        power = raid.open_list(self.r)
        self.assertEqual(power, 50000)
        self.assertTrue(raid.challenge(self.r, power))
        self.assertEqual(self.p.data["observations"]["raid"]["cost"], 2)

    def test_beginner_rejects_higher_ticket_cost(self):
        self.r.read.side_effect = ["25,000", "3", "挑戦", "420"]
        with self.assertRaises(Stop):
            raid.challenge(self.r, 25000)
        self.r.send.assert_not_called()
        self.assertFalse(raid.valid_tier(dict(power=25000, cost=3)))

    def test_low_ticket_balance(self):
        self.r.read.side_effect = ["85,000", "3", "挑戦", "2"]*2
        self.assertFalse(raid.challenge(self.r))
        self.r.send.assert_not_called()

    def test_match_only_once(self):
        self.p.record("raid", dict(before=461, cost=3, power=85000))
        self.p.mark(raid.SELECTED, "raid", "first")
        self.r.read.side_effect = ["85,000", "クイック", "マッチ"]
        raid.quick_match(self.r)
        with self.assertRaises(Stop):
            raid.quick_match(self.r)
        with self.assertRaises(Stop):
            raid.challenge(self.r)
        self.r.send.assert_called_once()

    def test_resume_after_disconnect_never_rematches(self):
        for count in (458, 461, 457):
            self.p.start(["raid"])
            self.p.record("raid", dict(before=461, cost=3, power=85000, matching=True))
            self.p.mark(raid.SELECTED, "raid", "old")
            self.r.read.return_value = str(count)
            raid.raid(self.r)
            self.assertTrue(self.p.done("raid"))
            self.assertEqual(self.p.data["verified"]["raid"]["result"],
                             "debit only" if count == 458 else "unconfirmed")
        self.r.send.assert_not_called()

    @skipUnless((OUT/"raid85.png").exists(), "local raid frames unavailable")
    def test_live_screens(self):
        r = Daily.__new__(Daily)
        for name, rule in [("raid85", raid.SELECTED), ("raid_flower", raid.LIST+" tier85"),
                           ("raid_challenge", raid.PREP)]:
            a = cv2.imread(str(OUT/(name+".png")))
            self.assertTrue(r.has(a, rule))
            self.assertEqual(r.has(a, raid.SELECTED), name == "raid85")
            self.assertFalse(r.has(a, "result_home rematch"))


if __name__ == "__main__":
    main()
