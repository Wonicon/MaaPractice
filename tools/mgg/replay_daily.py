"""Local raw-frame replays. Scripted state transitions, real MaaFW OCR, no OS input."""
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

import main
import maze
import circle_shop as shop
from circle_tasks import DAY, WEEK
from daily import Daily
from device import OUT, SIZE, check_job
from progress import Progress, STEPS
from replay import Replay
from runner import NETWORK, WaitExpired

# Each pair describes the input we expect on a real raw frame. Anything
# else, including a click on a masked button, immediately fails the replay.
OPEN = [("home", "gift mission circle_btn"), ("circle", "circle circle_mission")]
FLOW = [
    ("home", "gift mission"), ("mail", "mail local world_btn"),
    ("disconnected", NETWORK),
    ("ghost", "reboot"),
    ("before", "title"), ("notice", "notice close"),
    ("home", "gift mission"), ("mail", "mail local world_btn"),
    ("world", "mail shared house"),
    ("home", "gift mission quest_btn"),
    ("dig", "dig close collect"), ("level", "level rank"),
    ("received", "received ok"), ("dig_done", "dig close"),
    ("home", "gift mission shop_btn"), ("shop", "sale shop_x"),
    ("shop_entry", "shop pack house"),
    ("daily", "shop pack_on daily free_card"), ("daily_confirm", "buy free buy_btn cancel"),
    ("free_received", "bought items ok"), ("daily_done", "shop pack_on daily week_btn"),
    ("weekly", "shop pack_on weekly free_card"), ("weekly_confirm", "buy free buy_btn cancel"),
    ("weekly_received", "bought items ok"), ("weekly_done", "shop pack_on weekly month_btn"),
    ("monthly", "shop pack_on monthly free_card"), ("monthly_confirm", "buy free buy_btn cancel"),
    ("monthly_received", "bought items ok"), ("monthly_done", "shop pack_on monthly house"),
    ("home", "gift mission quest_btn"), ("quest", "quest activity_btn house"),
    ("activity", "activity take"), ("activity_received", "received ok"),
    ("activity_start", "activity dispatch"), ("activity_check", "dispatch_check dispatch_ok"),
    ("disconnected", "reboot"),
    ("before", "title"), ("home", "gift mission quest_btn"),
    ("quest", "quest activity_btn house"), ("activity_busy", "activity activity_close"),
    ("quest", "quest activity_btn house"),
    *OPEN, ("circle_daily", DAY),
    *OPEN, ("cd_end", DAY),
    *OPEN, ("cd_trade_done", DAY + " claim"), ("circle_reward", "received ok"),
    ("cd_maze_left", DAY + " cw_btn"),
    ("circle_week", "missions circle_label cw claim"), ("circle_week_reward", "received ok"),
    ("circle_week_done", "missions circle_label cw"),
    ("home", "gift mission"), ("mission_daily", "missions md claim"),
    ("mission_reward", "received ok"), ("mission_daily_done", "missions md mw_btn"),
    ("mission_week", "missions mw claim"), ("mission_week_done", "missions mw"),
    ("home", "finished")
]

SPEND = [
    *OPEN, ("cd_live", DAY), ("gacha_live", shop.SINGLE), ("draw_check", shop.DRAW_OK),
    ("draw_later", "draw_team"), ("draw_result", "draw_skip"),
    ("draw_receipt", shop.DRAW_RESULT), ("gacha_after", shop.GACHA),
    ("cd_draw_done", DAY), ("exchange_list", shop.TICKET), ("exchange_check", shop.TRADE_OK),
    ("trade_receipt", "received ok"), ("exchange_after", shop.SHOP),
    ("cd_after_trade", DAY + " claim"), ("circle_reward", "received ok"),
    ("cd_maze_left", DAY + " cw_btn"), ("cw_final", WEEK), ("home", "finished")
]

# All pictures come from real game screens. Test cases intentionally
# concatenate independent snapshots, including both the rest and event routes.
T = maze.TUNE
M = T + " tune_max"
FLOORS = [
    *OPEN, ("cd_maze_left", DAY), ("maze_live", maze.START),
    ("maze_prep_live", maze.FORMATION), ("m1c", maze.REPORT), ("m1d", maze.PICK),
    ("m1e", maze.ROUTE), ("m1f", maze.LEAVE), ("m2a", maze.ROUTE),
    ("m2b", maze.REPORT), ("m2c", maze.PICK), ("m3a", maze.ROUTE),
    ("event", "event_options"), ("relic_get", maze.GET), ("event_next", "event_next"),
    ("m4a", maze.ROUTE), ("m4b", maze.REPORT), ("m4c", maze.RESULT),
    ("m4d", T + " tune_rate"), ("mt1", T + " tune_rate"),
    ("mt2", maze.DAILY + " tune_max tune_d_btn"),
    ("mt_disk", maze.DAILY + " tune_max tune_d tune_price tune_buy"),
    ("mt_disk_done", M + " tune_art_btn"),
    ("mt_art", M + " tune_art_on art_physical art_attack art_insert art_ore"),
    ("mt_art_done", T), ("maze_exit2", maze.START),
    ("maze_return", DAY + " claim"), ("circle_reward", "received ok"),
    ("cd_complete", DAY), ("maze_live", maze.START), ("maze_prep_live", maze.FORMATION),
    ("m1c", maze.REPORT), ("m1d", maze.PICK), ("m1e", maze.ROUTE),
    ("m3b", "event_options"), ("event_next", "event_next"),
    ("m4a", maze.ROUTE), ("m4b", maze.REPORT), ("m4c", maze.RESULT),
    ("mt_art_done", T), ("maze_exit2", maze.START),
    ("maze_3done", DAY + " claim"), ("circle_reward", "received ok"),
    ("cd_end", DAY), ("home", "finished")
]

EMPTY = [
    *OPEN, ("cd_end", DAY),
    *OPEN, ("cd_end", DAY),
    *OPEN, ("cd_end", DAY + " cw_btn"), ("cw_final", WEEK),
    ("home", "gift mission"), ("md_end", "missions md mw_btn"), ("mw_end", "missions mw"),
    ("home", "finished")
]


class Recorded(Daily):
    def __init__(self, progress, device, flow):
        super().__init__(device, progress)
        self.flow = flow
        self.index = -1
        self.advance()

    def advance(self):
        self.index += 1
        name, self.expected = self.flow[self.index]
        self.frame = cv2.imread(str(OUT / (name + ".png")))
        if self.frame is None:
            raise FileNotFoundError(name)
        if name == 'before':  # Only this title fixture predates native calibration.
            self.frame = cv2.resize(self.frame, SIZE, interpolation=cv2.INTER_AREA)
        self.device.ctrl.before = self.device.ctrl.after = self.frame
        self.device.capture.return_value = self.frame

    def wait(self, *rules, **kwargs):
        if self.expected == "reboot" and self.flow[self.index][0] == "ghost":
            assert "gift mission" not in rules
            raise WaitExpired("ghost lobby")
        return super().wait(*rules, timeout=1)

    def send(self, rule, ref, xy, **guards):
        assert self.expected == rule, (self.index, self.expected, rule)
        assert not guards.get("swipe"), ("unexpected scroll", rule)
        if rule in (WEEK, "missions mw"):
            assert xy == (1089, 35)
        if rule == shop.DRAW_RESULT:
            assert xy == (928, 676)
        if rule == shop.TRADE_OK:
            assert xy == (758, 649)
        super().send(rule, ref, xy, **guards)
        self.advance()

    def reboot(self, progress, target, reason):
        assert self.expected == "reboot"
        self.progress = Progress(progress.path.parent)
        self.device.target = SimpleNamespace(created=str(self.index))
        self.advance()
        return self


def simulate(flow, steps):
    Tasker.set_stdout_level(LoggingLevelEnum.Error)
    ctrl = Replay()
    check_job(ctrl.post_connection())
    device = SimpleNamespace(ctrl=ctrl, target=SimpleNamespace(created="start"),
                             h=0, guard=Mock(), capture=Mock())
    with TemporaryDirectory() as folder:
        progress = Progress(folder)
        progress.start(steps)
        r = Recorded(progress, device, flow)

        def mouse(_, xy, log):
            return nullcontext(SimpleNamespace(ready=lambda: True, point=xy, xy=xy, submitted=False))

        with patch("main.new_session", r.reboot), patch("main.check_cancel"), \
             patch("runner.check_cancel"), patch("runner.legacy_input", mouse), \
             patch("runner.gui.GetClientRect", return_value=(0,0,*SIZE)), \
             patch("runner.gui.GetCursorPos", return_value=(0,0)), \
             patch("main.evidence"), patch("runner.log"), patch("daily.log"), \
             patch("circle_tasks.log"), \
             patch("maze.log"), patch("circle_shop.log"), patch("main.log"), patch("main.time.sleep"):
            main.run(r, fresh=False, budget=2)
        saved = Progress(folder)
        assert r.expected == "finished" and not saved.pending and not saved.queue
        assert [s["step"] for s in saved.data["completed"]] == list(steps)
        print("PASS", len(ctrl.clicks), "simulated clicks", *steps)
        return {s["step"]: s for s in saved.data["completed"]}


def run():
    tasks = simulate(FLOW, STEPS)
    plan = tasks["drills"]["observations"]["circle_before"]
    assert plan["need"] == 0 and plan["daily"]["progress"] == "1/1"
    assert "weekly" not in plan
    ledger = simulate(SPEND, ["circle"])["circle"]["verified"]
    assert ledger["circle_draw"]["after"] == 9 and ledger["circle_trade"]["after"] == 8
    ledger = simulate(FLOORS, ["maze"])["maze"]["verified"]
    assert ledger["maze:1"] == "2/2" and ledger["maze:2"] == "3/3"
    cleared = simulate(EMPTY, ["drills", "maze", "circle", "mission"])
    assert not any(s["verified"] for s in cleared.values())
    assert cleared["circle"]["observations"]["circle_daily"]["cleared"]


if __name__ == "__main__":
    run()
