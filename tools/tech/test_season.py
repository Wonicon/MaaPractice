"""Season Event tests. No physical input or game process."""
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from device import ROOT
import main
import season as s
from tech_tasks import Daily
from tech_runtime import Stop, STEPS

LOCAL = ROOT / "debug/tech/event"


def image(name):
    a = cv2.imread(str(LOCAL/(name+".png")))
    assert a is not None, name
    return a


def frame(*keys):
    a = np.zeros((720, 1280, 3), np.uint8)
    for key in keys:
        x, y, w, h = s.UI[key]
        ref = s.template(key)
        height, width = ref.shape[:2]
        a[y+4:y+4+height, x+4:x+4+width] = ref
    return a


class SeasonTests(unittest.TestCase):
    def setUp(self):
        self.r = Daily.__new__(Daily)

    def test_separate_entry(self):
        self.assertNotIn("event", STEPS)
        self.assertIn("event", main.TASKS)
        self.assertEqual(len(STEPS), 7)

    def test_season_and_party_guards(self):
        self.assertTrue(self.r.has(frame("book", "exchange", "mission", "season"), s.HUB))
        self.assertFalse(self.r.has(frame("book", "exchange", "mission"), s.HUB))
        self.assertTrue(self.r.has(frame("fixed", "party", "sortie"), s.PARTY))
        self.assertFalse(self.r.has(frame("fixed", "sortie"), s.PARTY))
        self.assertFalse(self.r.has(frame("event", "first"), s.LIST))

    def test_season_moves_between_columns_and_rows(self):
        r = Mock()
        r.progress.data = {}
        r.read.return_value = "2027/01/2511:59"
        for x, y in [(622, 239), (927, 239), (622, 384)]:
            a = frame()
            for cx, cy in [(622, 239), (927, 239), (622, 384)]:
                a[cy:cy+25, cx:cx+277] = (232, 120, 172)
                a[cy+2:cy+23, cx+5:cx+68] = s.template("first")
                if (cx, cy) != (x, y):
                    if cx == 927:
                        a[cy-74:cy-51, cx+68:cx+261] = s.template("attraction")
                    else:
                        a[cy-73:cy-29, cx+88:cx+232] = s.template("stamp_banner")
            a[384:409, 927:1204] = (60, 140, 250)
            self.assertEqual(s.season_card(r, a)[1], (x+141, y-52))
            r.progress.data = {"observations": {"period": "2026/12/3123:59"}}
            with self.assertRaises(Stop):
                s.season_card(r, a)
            r.progress.data = {}

    def test_resume_checks_banner_even_when_expiry_is_identical(self):
        r = Mock()
        r.read.return_value = "2027/01/2511:59"
        a = frame()
        a[239:264, 622:899] = (232, 120, 172)
        a[241:262, 627:690] = s.template("first")
        saved = s.banner_signature(a, (622, 132, 277, 103))
        r.progress.data = {"observations": {"period": r.read.return_value, "banner": saved}}
        a[135:148, 892:908] = 255
        self.assertEqual(s.season_card(r, a)[0], r.read.return_value)
        a[154:213, 630:870] = 127
        with self.assertRaises(Stop):
            s.season_card(r, a)

    def test_ambiguous_or_missing_card_never_clicked(self):
        r = Mock()
        r.progress.data = {}
        r.read.return_value = "2027/01/2511:59"
        a = frame()
        with self.assertRaises(Stop):
            s.season_card(r, a)
        for x in (622, 927):
            a[239:264, x:x+277] = (232, 120, 172)
            a[241:262, x+5:x+68] = s.template("first")
        with self.assertRaises(Stop):
            s.season_card(r, a)

    def test_next_marker_must_match_its_own_unlocked_icon(self):
        a = frame()
        a[153:178, 398:482] = s.template("next")
        a[256:296, 423:457] = s.template("locked")
        a[264:302, 178:221] = s.template("novel")
        self.assertIsNone(s.next_stage(a))
        a[256:296, 423:457] = 0
        with self.assertRaises(Stop):
            s.next_stage(a)
        a[264:302, 419:462] = s.template("novel")
        self.assertEqual(s.next_stage(a), (440, 281))

    def test_hint_only_on_dark_text(self):
        a = frame()
        box = (350, 200, 200, 32)
        lines = [("ここをタップしてください", box, .99)]
        a[200:232, 350:550:5] = 255
        self.assertEqual(s.hint_box(a, lines), box)
        self.assertIsNone(s.hint_box(a, lines+[("交換確認", box, .96)]))
        self.assertIsNone(s.hint_box(255-a, lines))

    @unittest.skipUnless((LOCAL/"ep4.png").exists(), "private event frames")
    def test_actual_pages(self):
        for key, rule in [("menu", s.QUEST), ("events", s.LIST),
                          ("season", s.HUB), ("story", s.MAP), ("s1", s.PLAY),
                          ("prep", s.PARTY), ("skip", s.SCENE), ("skip2", s.SKIP),
                          ("storyreward", s.UNLOCK), ("reward", s.REWARD),
                          ("storyresult", s.RESULT)]:
            self.assertTrue(self.r.has(image(key), rule), key)
        for name, x in [("story", 194), ("map2", 433), ("ep4", 698)]:
            self.assertEqual(s.next_stage(image(name)), (x, 281))


    def test_raid_selects_maximum_once(self):
        import season_raid as raid
        r = Mock()
        r.read.side_effect = ["報酬8倍", "挑戦"]
        with patch.object(raid, "verify", return_value=((8, 100000, 100000, 8, 1), "after")), \
                patch.object(raid.time, "sleep"):
            self.assertEqual(raid.maximum(r, 8, 100000, 1, "before"), (8, "after"))
            r.send.assert_called_once()
            with self.assertRaises(Stop):
                raid.maximum(r, 100, 100000, 2, "wrong")
            r.send.assert_called_once()

    def test_raid_unknown_debit_does_not_retry(self):
        import season_raid as raid
        r = Mock()
        r.progress.effect = "season_raid_108"
        r.progress.data = {"observations": {"season_raid_108": {"before": 108, "cost": 20}}}
        with patch.object(raid, "verify", return_value=(108, None)):
            with self.assertRaises(Stop):
                raid.battles(r)
        r.send.assert_not_called()
        r.ack.assert_not_called()
        with patch.object(raid, "verify", return_value=(88, None)):
            self.assertEqual(raid.reconcile(r), 88)
        r.ack.assert_called_once_with(dict(after=88))

    @unittest.skipUnless((LOCAL/"deck2.png").exists(), "private raid frames")
    def test_raid_recognition(self):
        import season_raid as raid
        for k in ("raid", "max", "board2", "max2"):
            self.assertTrue(self.r.has(image(k), raid.BOARD))
        self.assertTrue(s.match(image("season"), "raid_lock"))
        self.assertFalse(s.match(image("hub"), "raid_lock"))
        self.assertTrue(self.r.has(image("deck2"), raid.DECK))
        self.assertTrue(self.r.has(image("rresult5"), raid.RESULT))


    def test_locked_and_ineligible_are_distinct(self):
        import season_raid as raid
        r = Mock()
        costs = {raid.ROWS[0]: "120,000", raid.ROWS[1]: "100,000",
                 raid.ROWS[2]: "80,000", raid.ROWS[3]: "40,000",
                 raid.POWER: "100,000", raid.TICKETS: "68", raid.COST: "1"}
        r.read.side_effect = lambda a, box, line: costs[box]
        self.assertEqual(raid.inspect(r, frame("top_lock")), (68, 100000, 100000, 1, 1))
        self.assertEqual(raid.inspect(r, frame("top_lock"), 100000), (68, 80000, 100000, 1, 2))
        self.assertEqual(raid.inspect(r, frame(), 80000), (68, 40000, 100000, 1, 3))
        with self.assertRaises(Stop):
            raid.inspect(r, frame(), 40000)

    @unittest.skipUnless((LOCAL/"deck3.png").exists(), "private raid frames")
    def test_grey_match_never_authorizes_submission(self):
        import season_raid as raid
        self.assertTrue(self.r.has(image("deck3"), raid.BLOCKED))
        self.assertFalse(self.r.has(image("deck3"), raid.DECK))
        self.assertFalse(self.r.has(image("deck2"), raid.BLOCKED))
        self.assertTrue(self.r.has(image("afterfall"), raid.BOARD))

    def test_dont_fallback_on_unclear_power(self):
        import season_raid as raid
        r = Mock()
        with patch.object(raid, "verify", return_value=((80000, 84668), None)):
            with self.assertRaises(Stop):
                raid.fallback(r, 80000)
        r.send.assert_not_called()


@unittest.skipUnless((LOCAL/"rd48.png").exists(), "private season replay")
class EventReplay(unittest.TestCase):
    """Advance the saved frame only on an expected click. Keep real OCR."""
    def setUp(self):
        from tempfile import TemporaryDirectory
        from maa.define import LoggingLevelEnum
        from maa.tasker import Tasker
        from device import check_job
        from progress import Progress
        from replay import Replay
        import tech_runtime as rt

        tmp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        Tasker.set_log_dir(tmp.name)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        self.p = Progress(tmp.name, steps=main.TASKS)
        self.p.start(["event"])
        ctrl = Replay()
        ctrl.before = ctrl.after = image("lobby")
        check_job(ctrl.post_connection())
        device = Mock(ctrl=ctrl)
        device.capture.side_effect = self.capture
        device.target.created = "offline"
        self.r = Daily(device, self.p)
        self.r.send = self.send
        self.enterContext(patch.object(rt, "check_cancel"))
        self.enterContext(patch.object(rt, "log"))
        self.enterContext(patch.object(rt.time, "sleep"))
        self.enterContext(patch("season_raid.log"))

    def capture(self):
        self.frames += 1
        self.assertLess(self.frames, 12, f"Stuck at {self.name}")
        return self.a

    def advance(self):
        self.name, self.xy = next(self.timeline)
        self.a = image(self.name)
        self.frames = 0

    def play(self, steps):
        self.timeline = iter(steps)
        self.advance()

    def send(self, rule, ref, xy, *, effect=None, **kw):
        self.assertTrue(self.r.has(ref, rule), self.name)
        self.assertEqual(self.xy, xy, self.name)
        self.p.mark(rule, effect, "offline")
        self.advance()

    def test_story(self):
        self.play([("lobby", (724, 669)), ("menu", (1164, 657)), ("events", (1068, 187)),
                   ("season", (874, 518)), ("story", (194, 281)), ("s1", (748, 528)),
                   ("skip", (1089, 49)), ("skip2", (749, 562)), ("storyreward", (640, 636)),
                   ("reward", (639, 525)), ("map2", (433, 281)), ("prep", (1181, 623)),
                   ("skip", (1089, 49)), ("skip2", (749, 562)), ("storyresult", (945, 628)),
                   ("after2", (748, 528)), ("skip", (1089, 49)), ("skip2", (749, 562)),
                   ("reward", (639, 525)), ("ep4", (698, 281)), ("ep6", (1181, 623)),
                   ("ep8", (945, 628)), ("timed", (60, 649)), ("hub", None)])
        s.enter(self.r)
        s.story(self.r)
        self.assertIsNone(self.xy)
        self.assertEqual(self.p.data["observations"]["story"]["next_date"], "2026年12月21日")

    def test_fallback(self):
        import season_raid as raid
        self.play([("deck3", (60, 667)), ("ra48", (172, 474)), ("rb48", (1079, 634)),
                   ("rc48", (1155, 572)), ("rd48", (1176, 620)),
                   ("rresult5", (1043, 625)), ("board2", None)])
        cap = raid.fallback(self.r, 100000)
        self.assertEqual(cap, 100000)
        n, power, cost, a = raid.highest(self.r, cap)
        self.assertEqual((n, power, cost), (48, 80000, 1))
        cost, a = raid.maximum(self.r, n, power, cost, a, cap)
        raid.queue(self.r, n, power, cost, a)
        self.assertEqual(self.p.effect, "season_raid_48")
        self.assertIsNone(self.xy)


    @unittest.skipUnless((LOCAL/"rc8.png").exists(), "private final raid frames")
    def test_remaining_tickets_and_final_button(self):
        import season_raid as raid
        for k, value in (("raid", 108), ("board2", 88), ("board3", 68),
                         ("ra48", 48), ("ra28", 28), ("ra8", 8), ("lastafter", 0)):
            self.assertEqual(raid.tickets(self.r, image(k)), value)
        a = image("rc8")
        self.assertEqual(raid.inspect(self.r, a, 100000), (8, 80000, 80000, 8, 2))
        self.assertEqual(raid.maximum(self.r, 8, 80000, 8, a, 100000)[0], 8)
        self.play([("r5end", (934, 625)), ("ra8", None)])
        raid.return_to_board(self.r)
        self.assertIsNone(self.xy)


    @unittest.skipUnless((LOCAL/"m4.png").exists(), "private mission frames")
    def test_all_red_badges_including_partial_bottom_tab(self):
        import season_rewards as sr
        self.play([("missionhub", (552, 498)), ("m1", (1034, 638)), ("m1reward", (636, 525)),
                   ("m1done", (246, 430)), ("m2", (1034, 638)), ("m2reward", (636, 525)),
                   ("m2done", (246, 551)), ("m3", (1034, 638)), ("m3reward", (636, 525)),
                   ("m3done", (1098, 58)), ("m4", None)])
        sr.missions(self.r)
        self.assertIsNone(self.xy)
        self.assertEqual(len(self.p.data["verified"]), 3)

    @unittest.skipUnless((LOCAL/"pickresult.png").exists(), "private exchange frames")
    def test_pickup_six_then_save_760(self):
        import season_rewards as sr
        self.play([("m4", (553, 543)), ("shop", (396, 407)), ("pickup", (842, 477)),
                   ("pick6", (750, 562)), ("pickresult", (637, 560)), ("shopafter", (1223, 105)),
                   ("m4", None)])
        sr.exchange(self.r)
        self.assertIsNone(self.xy)
        self.assertEqual(self.p.data["observations"]["saving"], dict(item="pickup", left=4, coins=760))
        self.assertEqual(self.p.data["verified"]["season_exchange_pickup"]["quantity"], 6)

    @unittest.skipUnless((LOCAL/"breaks.png").exists(), "private trade card frames")
    def test_card_names_limits_prices_and_wrong_checkout(self):
        import season_rewards as sr
        for item in sr.ITEMS:
            b = image("breaks" if item in sr.ITEMS[1:4] else "shopafter")
            y = sr.position(b, item)
            stock, balance = sr.card(self.r, b, item, y)
            self.assertEqual(balance, 760)
            self.assertEqual(stock, 4 if item.key == "pickup" else item.limit)
        for item, n in ((sr.ITEMS[0], 5), (sr.ITEMS[1], 6)):
            with self.assertRaises(Stop):
                sr.checkout(self.r, image("pick6"), item, 6760, n)


    @unittest.skipUnless((LOCAL/"rd68.png").exists(), "private combined replay")
    def test_combined_event_raid_ladder_and_rewards(self):
        steps = [("lobby", (724, 669)), ("menu", (1164, 657)), ("events", (1068, 187)),
                 ("hub", (874, 518)), ("timed", (60, 649)), ("hub", (1032, 515)),
                 ("raid", (1079, 634)), ("max", (1155, 572)), ("rprep", (1176, 620)),
                 ("rresult5", (1043, 625)), ("board2", (1079, 634)), ("max2", (1155, 572)),
                 ("deck2", (1176, 620)), ("raidresult2", (1043, 625)),
                 ("board3", (1079, 634)), ("afterfall", (1155, 572)),
                 ("deck3", (60, 667))]
        for n, result in [("68", "rresult5"), ("48", "rresult5"), ("28", "r5end"), ("8", "result8")]:
            steps.extend([("afterfall" if n == "68" else "ra"+n, (172, 474)),
                          ("rb"+n, (1079, 634)), ("rc"+n, (1155, 572)),
                          ("rd"+n, (1176, 620)), (result, (1043 if int(n)>28 else 934, 625))])
        steps.extend([("lastafter", (60, 648)), ("afterraid", (1068, 187)),
                      ("missionhub", (552, 498)), ("m1", (1034, 638)), ("m1reward", (636, 525)),
                      ("m1done", (246, 430)), ("m2", (1034, 638)), ("m2reward", (636, 525)),
                      ("m2done", (246, 551)), ("m3", (1034, 638)), ("m3reward", (636, 525)),
                      ("m3done", (1098, 58)), ("m4", (553, 543)), ("shop", (396, 407)),
                      ("pickup", (842, 477)), ("pick6", (750, 562)), ("pickresult", (637, 560)),
                      ("shopafter", (1223, 105)), ("m4", (139, 648)), ("lobby", None)])
        self.play(steps)
        with patch("season.log"):
            s.run(self.r)
        self.assertEqual(self.name, "lobby")
        self.assertIsNone(self.xy)
        self.assertIsNone(self.p.pending)
        self.assertEqual(self.p.data["observations"]["saving"]["coins"], 760)
        self.assertEqual(len(self.p.data["verified"]), 10)


class Priorities(unittest.TestCase):
    def test_white_tab_with_dark_text_is_not_selected(self):
        import season_rewards as sr
        a = frame()
        a[480:500, 170:215] = 255
        a[486:490, 170:185] = 80
        self.assertFalse(sr.selected_tab(a, 5))
        a[480:500, 170:215] = (140, 70, 255)
        self.assertTrue(sr.selected_tab(a, 5))

    def test_currency_variants_must_match(self):
        import season
        import season_rewards as sr
        for suffix in ("", "_red", "_pink"):
            a = frame()
            for key in ("wallet", "cash"):
                icon = season.template(key+suffix)
                x, y, _, _ = season.UI[key]
                h, w = icon.shape[:2]
                a[y:y+h, x:x+w] = icon
                self.assertEqual(sr.currency(a, key), suffix)
            a[354:379, 325:353] = season.template("medal"+suffix)
            self.assertTrue(sr.medal_matches(a, 396, 326))
        a[354:379, 325:353] = season.template("medal_red")
        self.assertFalse(sr.medal_matches(a, 396, 326))

    def test_shifted_card_and_dropped_quantity_digit(self):
        import season_rewards as sr
        r = Mock()
        item = sr.ITEMS[1]
        with patch.object(sr, "locate", return_value=(.91, (396, 365))):
            x, y = sr.find_icon(None, item)
            self.assertEqual((x, y), (396, 448))
            self.assertIsNone(sr.position(None, item))
            item = sr.replace(item, x=x)
            r.read.side_effect = [item.name, "1/15", "", "15/15", "15/15", "15/15", "300"]
            with patch.object(sr, "wallet", return_value=1936), patch.object(sr, "currency", return_value="_red"):
                self.assertEqual(sr.card(r, None, item, y), (15, 1936))

    def test_complete_each_tier_before_the_next(self):
        import season_rewards as sr
        r = Mock()
        r.progress.pending = None
        r.progress.done.return_value = False
        with patch.object(sr.time, "sleep"), patch.object(sr, "find", return_value=(396, 326)), \
                patch.object(sr, "verify", side_effect=[
                    ((0, 4760), None), ((15, 4760), None), ((15, 260), None)]), \
                patch.object(sr, "trade", side_effect=[15, 2]) as trade:
            sr.exchange(r)
        self.assertEqual([args[0][1].key for args in trade.call_args_list], ["parfait", "float"])
        r.progress.record.assert_called_once_with("saving", dict(item="float", left=13, coins=60))

    def test_insufficient_for_pickup_keeps_entire_balance(self):
        import season_rewards as sr
        r = Mock()
        r.progress.pending = None
        r.progress.done.return_value = False
        with patch.object(sr.time, "sleep"), patch.object(sr, "find", return_value=(396, 326)), \
                patch.object(sr, "verify", return_value=((4, 760), None)), \
                patch.object(sr, "trade") as trade:
            sr.exchange(r)
        trade.assert_not_called()
        r.progress.record.assert_called_once_with("saving", dict(item="pickup", left=4, coins=760))

    def test_reward_tickets_do_not_restart_the_raid(self):
        from types import SimpleNamespace
        r = Mock()
        r.progress = SimpleNamespace(queue=["event"], data={"observations": {}},
                                     pending=None, record=Mock())
        order = []
        r.wait.return_value = (s.HUB, None)
        with patch.object(s, "log"), patch.object(s, "enter"), \
                patch.object(s, "story", lambda r: order.append("story")), \
                patch("season_raid.raid", lambda r: order.append("raid")), \
                patch("season_rewards.missions", lambda r: order.append("missions")), \
                patch("season_rewards.exchange", lambda r: order.append("exchange")):
            s.run(r)
        self.assertEqual(order, ["story", "raid", "missions", "exchange"])
        self.assertIsNone(r.wait_interrupt)
        self.assertEqual(r.nav.call_args.args[-1], "home")
