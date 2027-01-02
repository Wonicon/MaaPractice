"""One pass through the Tech daily tasks."""
from functools import lru_cache
import time

import cv2

from tech_runtime import ASSETS, NETWORK, TITLE, Interrupted, Runner, Stop, WaitExpired, log, crop

COUNTER = "ticket_title counter_x"
REINFORCE = "training_btn quest_back"
RAID_MENU = "raid_icon quest_back"
EXP = "slot1 exp_home"
REWARD = "exp_reward loot_ok"
AGAIN = "again dispatch"
LOGIN = {
    "info": ("info_title", (554, 67, 170, 72), (1145, 102)),
    "news_next": ("login_update_news_next", (718, 618, 175, 76), (800, 656)),
    "news_close": ("login_update_news_close", (539, 618, 200, 76), (638, 657)),
}
STAMP_HOME = "ev_stamp_title ev_stamp_home stamp_bright"
BACK = {
    "ev_store ev_coins ev_close ev_wallet": (1223, 105),
    "ev_story_back ev_story_home ev_ex_map": (139, 648),
    "ev_deck_back ev_ex_pass ev_ex_cost ev_ex_start ev_ex_name ev_ex_ranks": (59, 666),
    "gc_history gc_free_gems gc_home": (139, 650),
    "gc_confirm gc_cancel": (530, 534),
    "pass_title quest_back": (58, 650),
    "challenge_title challenge_tab quest_back": (58, 648),
    "quest_back event_title ev_tab": (58, 650),
    "gift_title gift_x": (973, 79),
    "club_title club_x": (1053, 107),
    "clock_title exp_home": (139, 649),
    "minigame_rules minigame_close": (1223, 54),
    "minigame_title quest_back": (58, 648),
    "fs_confirm fs_zero": (972, 71),
    "quest_back ev_tab ev_schedule": (60, 650),
    "ev_season ev_mission ev_exchange ev_book ev_story_home": (139, 648),
    "ev_story_back ev_story_home ev_story_map": (139, 648),
    STAMP_HOME: (138, 661),
    "goods goods_x": (1222, 103), "store house": (175, 667),
    "missions mission_x": (1099, 57),
    "mission_reward mission_ok": (638, 526),
    "ticket_reward loot_ok": (639, 528),
    COUNTER: (962, 81), "town house": (175, 667), EXP: (139, 657),
    RAID_MENU: (60, 650),
    "raid_ticket raid_house raid_challenge": (139, 650),
    "training_title training_normal": (58, 647),
    "tr_hub quest_back": (60, 650),
    "tr_confirm": (532, 562), "tr_short": (640, 493),
    "tr_prep": (58, 647),
    **{"tr_map_"+k: (58, 647) for k in ("level", "love", "limit", "skill")},
}


@lru_cache(None)
def template(name):
    t = cv2.imread(str(ASSETS / (name+".png")))
    if t is None:
        raise FileNotFoundError(name)
    return t


def score(a, name, roi):
    return cv2.minMaxLoc(cv2.matchTemplate(crop(a, roi), template(name), 5))[1]


class Daily(Runner):
    def match(self, a, name):
        if name in ("goods_btn", "raid_ticket", "ep_love", "ep_battle"):
            return super().match(a, name) or super().match(a, name + "_alt")
        if name == "ev_auto" and super().match(a, "story_auto_on"):
            return True
        if name == "stamp_bright":
            # The stamp confirmation dialog leaves the underlying board visible.
            return a[35:55, 510:561].mean() > 235
        if name.startswith("ev_"):
            import season
            if name == "ev_tab" and self.has(a, "event_title event_selected"):
                return True
            if name in ("ev_wallet", "ev_cash"):
                icon = "season_coin" if name == "ev_wallet" else "season_cash"
                if super().match(a, icon) and season.locate(a, name[3:])[0] >= .72:
                    return True
            return season.match(a, name[3:])
        if name == "exp_home":
            return score(a, "tech_expedition_home", (90, 600, 105, 120)) > .9
        if name in ("collect", "collect_off"):
            light = cv2.mean(a[653:680, 1107:1235])[0]
            return ((light > 205 if name == "collect" else 139 < light < 190)
                    and score(a, "tec_expedition_accept_all", (1034, 602, 236, 117)) > .85)
        if name == "working":
            return score(a, "tech_expedition_working", (432, 170, 830, 410)) > .91
        if name == "dispatch":
            return score(a, "tech_expedition_again", (636, 475, 247, 149)) > .79
        if name == "result_home":
            return score(a, "raid_go_home", (85, 575, 118, 124)) > .88
        if name == "rematch":
            similarity = score(a, "battle_again", (640, 560, 294, 120))
            return similarity > .84 or (similarity > .77 and super().match(a, "raid_top"))
        if name.startswith("bonus_"):
            import bonus
            return bonus.match(name, a)
        if name == "player_rank":
            return score(a, "tech_player_rank", (331, 448, 203, 58)) > .90
        if name == "rank":
            return score(a, "tech_rank_up", (362, 247, 557, 118)) > .84
        if name == "tap_close":
            return score(a, "tech_sale_tap_close", (529, 654, 224, 45)) > .88
        if name == "home":
            return (score(a, "tech_home", (88, 635, 202, 75)) > .85
                    and super().match(a, "mail"))
        if name == "ticket_btn":
            return score(a, "tech_tickets", (1051, 520, 100, 83)) > .9
        if name in LOGIN:
            img, roi, (x, y) = LOGIN[name]
            if name in ("news_next", "news_close"):
                # Normalized matching also accepts dimmed buttons. The blank
                # area left of the label is white when enabled, grey (~185) otherwise.
                if min(cv2.mean(a[y-10:y+10, x-40:x-25])[:3]) < 220:
                    return False
            return score(a, img, roi) > .91
        return super().match(a, name)

    def lobby(self, startup=False):
        """Leave only known pages. Require the actual title after a network error."""
        if startup and self.progress.queue[:1] == ["event"] and not self.progress.pending:
            # Dismiss a late story overlay before leaving via the known map.
            # Re-enter and verify the event banner before resuming gameplay.
            import season
            a = self.device.capture()
            if self.has(a, season.UNLOCK):
                self.send(season.UNLOCK, a, (640, 636), animated=True)
                _, a = self.wait(season.REWARD, season.MAP)
            if self.has(a, season.REWARD):
                self.send(season.REWARD, a, (639, 525))
        logging_in = startup
        retried = False
        submitted = False
        deadline = time.monotonic()+105
        for _ in range(30):
            try:
                # The lobby has its own startup deadline. Poll for login bonuses
                # promptly even if the previous frame was a long loading screen.
                rule, a = self.wait(NETWORK, *(() if submitted else (TITLE,)), *LOGIN, "home", *BACK,
                                    timeout=3 if logging_in or self.progress.queue[:1] == ["login"] else 6,
                                    extend_loading=False)
            except WaitExpired as exc:
                import bonus
                a = self.device.capture()
                if logging_in or self.progress.queue[:1] == ["login"]:
                    try:
                        if bonus.dismiss(self, a):
                            deadline = time.monotonic()+105
                            time.sleep(.7)
                            continue
                    except Interrupted as change:
                        log("bonus_recheck", reason=str(change))
                        continue
                if not logging_in and self.overlay(a) != "loading":
                    raise Stop("不认识当前页面，未尝试盲点返回") from exc
                if time.monotonic() < deadline:
                    continue
                raise
            if rule == NETWORK:
                if self.progress.pending or retried:
                    raise WaitExpired("重登失败或有待确认提交")
                log("return_to_title")
                self.send(rule, a, (943, 250))
                self.wait(TITLE, timeout=65)
                logging_in = retried = True
                submitted = False
                deadline = time.monotonic()+105
            elif rule == TITLE:
                self.send(rule, a, (640, 551), animated=True)
                logging_in = submitted = True
                time.sleep(2)
            elif rule == "home":
                # Edge can render the lobby for several seconds before the
                # first daily login calendar covers it.
                time.sleep(5 if submitted else 1.3 if logging_in else .3)
                latest = self.device.capture()
                if not self.overlay(latest) and self.has(latest, "home"):
                    return
            else:
                xy = LOGIN[rule][2] if rule in LOGIN else BACK[rule]
                self.send(rule, a, xy)
                if rule in (STAMP_HOME, "store house", "gc_history gc_free_gems gc_home",
                            "ev_season ev_mission ev_exchange ev_book ev_story_home",
                            "ev_story_back ev_story_home ev_story_map", "ev_story_back ev_story_home ev_ex_map"):
                    self.wait("home", timeout=50)
                    return
                time.sleep(1)
        raise Stop("回大厅次数超限，检查弹窗")

    def stone(self):
        import stone
        stone.stone(self)

    def reinforce(self):
        import training
        p = self.progress
        if p.effect == "tickets":
            self.ack("unconfirmed after reconnect, do not collect twice")
        if not p.done("tickets") and not p.pending:
            self.nav("home ticket_btn", (1091, 560), COUNTER+" normal", COUNTER)
            time.sleep(.6)
            rule, a = self.wait(COUNTER+" normal", COUNTER)
            if rule.endswith("normal"):
                self.send(rule, a, (749, 621), effect="tickets")
                self.wait("ticket_reward loot_ok", timeout=45)
                self.ack("normal collection")
                self.nav("ticket_reward loot_ok", (639, 528), COUNTER)
            else:
                p.record("tickets", "normal collection unavailable")
            self.nav(COUNTER, (962, 82), "home")
        self.nav("home quest_btn", (724, 669), REINFORCE, "tr_hub", timeout=40)
        self.nav(REINFORCE, (555, 658), "tr_hub", timeout=30)
        training.train(self)
        self.nav("tr_hub quest_back", (60, 648), "home", timeout=40)

    def episode(self):
        from episode import run
        run(self)

    def raid(self):
        from raid import raid
        raid(self)

    def expedition(self):
        p = self.progress
        ready, idle = EXP+" collect", EXP+" collect_off"
        self.nav("home town_btn", (372, 666), "town exp_btn", ready, idle, timeout=40)
        self.nav("town exp_btn", (938, 85), ready, idle, timeout=40)
        time.sleep(.5)
        rule, a = self.wait(ready, idle)
        if p.effect:
            if p.effect == "dispatch" and self.has(a, idle+" working"):
                self.ack("working after reconnect")
            else:
                if p.effect not in ("collect", "dispatch") or (
                        p.pending["session"] == self.device.target.created):
                    raise Stop("远征提交尚待重登核实")
                self.ack("unconfirmed after reconnect")
                p.record("expedition", "interrupted, check dispatch manually")
                self.nav(rule, (139, 658), "home", timeout=40)
                return
        if rule == ready and not p.done("collect"):
            self.send(ready, a, (1149, 668), effect="collect")
            self.wait(REWARD)
            self.ack("rewards received")
            self.nav(REWARD, (640, 526), AGAIN)
            _, dialog = self.wait(AGAIN)
            self.send(AGAIN, dialog, (748, 566), effect="dispatch")
            self.wait(idle+" working", timeout=35)
            self.ack("working")
        elif p.done("collect") and not p.done("dispatch"):
            p.record("expedition", "check dispatch manually")
            log("skipped", task="expedition", reason="已收取但无法核实再派遣")
        elif rule == idle:
            p.record("expedition", "nothing to collect")
        self.nav(EXP, (139, 658), "home", timeout=40)

    def free_ten(self):
        import free_ten
        free_ten.run(self)

    def mission(self):
        from mission import mission
        mission(self)

    def event(self):
        import season
        season.run(self)

    def stamp(self):
        import stamp
        stamp.run(self)
