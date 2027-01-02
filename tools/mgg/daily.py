"""Daily routines. A checkpoint is advanced only after returning to the lobby."""
import re
import time

import circle_shop
import maze
from circle_tasks import DAY, WEEK, scan_drills
from runner import PREVIOUS_RANK, Runner, Stop, log

HOME = "gift mission"
LOGIN_BONUSES = {
    "limited_memory ten_close ten_move": (640, 630),
    "newyear_ten ten_close ten_move": (640, 630),
    "pickup_login pickup_x": (1236, 42),
    "monthly_calendar monthly_login pickup_x": (1236, 42),
    "gem_pass gem_pass_x": (1250, 30),
    "idle_pass_title idle_pass_receipt idle_pass_close": (640, 649),
    "notice close": (640, 649),
}
DRILL_CHOICE = 'regular_drill combined_drill'
QUEST = "quest activity_btn house"
REWARD = "received ok"
ACT = "activity activity_close"


class Daily(Runner):
    def lobby(self):
        pages = (*LOGIN_BONUSES, "overlay_x", REWARD, HOME)
        rule, a = self.wait(*pages, "title", timeout=90)
        if rule == "title":
            rule, a = self.nav("title", (640, 625), *pages, animated=True, timeout=150)
        for _ in range(16):
            if rule == HOME:
                time.sleep(1.5)
                rule, a = self.wait(*pages, timeout=15)
                if rule == HOME:
                    return
            xy = LOGIN_BONUSES.get(rule, (1236, 43) if rule == "overlay_x" else (640, 649))
            self.send(rule, a, xy, animated=rule == "overlay_x")
            time.sleep(.9)
            rule, a = self.wait(*pages, timeout=45)
        if rule != HOME:
            raise Stop("连续登录弹窗过多，暂停检查")

    def home(self, page):
        self.nav(page, (1089, 35), HOME, timeout=30)

    def free_ten(self):
        import free_ten
        free_ten.run(self)

    def mail(self):
        if self.progress.done("world mail"):
            return
        self.nav(HOME, (1226, 162), "mail local world_btn", "mail shared")
        rule, a = self.nav("mail local world_btn", (83, 360), "mail shared")
        time.sleep(.6)
        _, a = self.wait("mail shared")
        if self.has(a, "empty"):
            self.words(a, "mail shared empty")
            self.reconcile("world mail", True)
            self.progress.record("world mail", "empty")
            log("empty", task="world mail")
        else:
            roi = (1060, 558, 178, 41)
            if (not self.has(a, "mail shared") or
                    self.v.read(a, roi, line=True) != "一括受取"):
                raise Stop("共享邮箱状态未知")
            self.reconcile("world mail", False)
            self.send("mail shared", a, (1148, 579), extra=[roi], effect="world mail")
            self.wait(REWARD, timeout=60)
            self.ack("world mail")
            self.nav(REWARD, (640, 649), "mail shared empty")
        self.home("mail shared house")

    def claim(self, page, *, effect=None):
        effect = effect or page
        if self.progress.done(effect):
            return
        if self.progress.effect and self.progress.effect != effect:
            return  # resuming the weekly tab
        off = page + " claimed"
        clear = page + " mission_clear"
        end = (clear, off)
        rule, a = self.wait(page + " claim", *end)
        if rule in end or self.progress.effect == effect:
            time.sleep(1 if self.progress.effect == effect else .35)
            rule, a = self.wait(page + " claim", *end)
            self.words(a, clear if rule == clear else page + " claim")
            self.reconcile(effect, rule in end)
        if rule in end:
            self.progress.record(effect, "cleared" if rule == clear else "nothing to claim")
            return
        self.send(rule, a, (1149, 664), effect=effect)
        # A points-only award has no OK dialog. During the chest animation
        # the button also dims briefly, so wait for a stable outcome.
        rule, _ = self.wait(REWARD, *end, timeout=60)
        if rule in end:
            time.sleep(3)
            rule, _ = self.wait(REWARD, *end)
        # Contribution chests can show another receipt several seconds after
        # the mission list reappears. Only dismiss recognized OK dialogs.
        for _ in range(4):
            if rule == REWARD:
                self.nav(REWARD, (640, 649), *end)
                time.sleep(4 if page in (DAY, WEEK) else 1)
            rule, a = self.wait(REWARD, *end, timeout=30)
            if rule != REWARD:
                break
        else:
            raise Stop("任务奖励弹窗过多，暂停核对")
        self.words(a, clear if rule == clear else page + " claim")
        self.progress.record(effect, "cleared" if rule == clear else "claimed")
        self.ack(effect)

    def circle_day(self):
        self.nav(HOME + " circle_btn", (546, 661), "circle circle_mission")
        page, _ = self.nav("circle circle_mission", (1018, 121), DAY, WEEK, REWARD)
        if page == REWARD:
            page = self.circle_entry_reward()
        if page == WEEK:
            self.nav(WEEK, (72, 317), DAY)

    def circle_entry_reward(self):
        # A contribution chest can open immediately upon entering missions.
        page, _ = self.nav(REWARD, (640, 649), DAY, WEEK)
        return page

    def circle_week(self):
        self.nav(DAY + " cw_btn", (72, 404), WEEK)

    def check_drills(self):
        self.circle_day()
        day = scan_drills(self)
        self.home(DAY)
        plan = dict(daily=day, need=day["need"])
        log("circle_drills", **plan)
        return plan

    def circle(self):
        circle_shop.complete(self)

    def circle_weekly(self):
        import circle_weekly
        circle_weekly.complete(self)

    def maze(self):
        maze.complete(self)

    def event(self):
        import event_tasks
        event_tasks.complete(self)

    def seven_days(self):
        import seven_days
        seven_days.run(self)

    def simulation(self):
        import simulation
        self.nav(HOME + " quest_btn", (765, 674), QUEST)
        self.nav(QUEST + " sim_btn", (836, 443), simulation.MAP)
        simulation.run(self)
        self.home(simulation.MAP)

    def mission(self):
        self.nav(HOME, (1226, 240), "missions md")
        self.claim("missions md")
        self.nav("missions md mw_btn", (78, 356), "missions mw")
        self.claim("missions mw")
        status = self.progress.data.get("observations", {}).get("missions mw")
        log("weekly_status", cleared=status == "cleared", outcome=status)
        self.home("missions mw")

    def relic(self):
        # Only close the reward overlay. The page underneath can vary.
        source = "relic_get relic_x"
        self.wait(source, timeout=5)
        self.nav(source, (1236, 43), "event_next", "route route_btn", "relic_choice",
                 "maze_result", timeout=5)

    def open_dig(self, *dest):
        # The mining shortcut moves to the right when the adjacent banner
        # disappears. Identify it by its timer, not the animated characters.
        source = HOME + " quest_btn"
        rule, a = self.wait(*dest, source)
        if rule != source:
            return rule, a
        timer = (1109, 562, 148, 30)
        if re.fullmatch(r"[0-9]{1,3}時間[0-5]?[0-9]分", self.v.read(a, timer, line=True)):
            return self.nav(source, (1183, 526), *dest, extra=[timer], animated=True)
        return self.nav(source, (975, 526), *dest, animated=True)

    def dig(self):
        if self.progress.done("free_quick"):
            return
        if self.progress.done("dig") or self.progress.effect == "free_quick":
            self.open_dig("dig close")
            self.free_quick()
            self.nav("dig close", (640, 650), HOME)
            return
        rule, a = self.open_dig("dig close collect", "dig close dig_disabled")
        if self.has(a, "dig_disabled"):
            time.sleep(.35)
            rule, a = self.wait("dig close collect", "dig close dig_disabled")
            self.words(a, "dig")
            if self.has(a, "dig_disabled"):
                self.progress.record("dig", "disabled")
        self.reconcile("dig", self.has(a, "dig_disabled"))
        if self.has(a, "collect"):
            self.send(rule, a, (958, 565), effect="dig")
            rule, _ = self.wait(REWARD, "level rank", timeout=60)
            if rule == "level rank":
                self.nav(rule, (632, 230), REWARD)
            self.ack("dig")
            self.nav(REWARD, (640, 649), "dig close")
        self.free_quick()
        self.nav("dig close", (640, 650), HOME)

    def free_quick(self):
        time.sleep(.6)
        _, a = self.wait("dig close")
        # K-rounded balances cannot prove a zero price. Require the explicit
        # zero and an empty prefix to its left before opening the dialog.
        price = self.v.read(a, (722,550,28,29), line=True)
        free = price == "0" and a[555:574,683:727].min(axis=2).max() <= 195
        if self.progress.effect == "free_quick":
            if not price.isdecimal():
                raise Stop("时短价格不清晰，无法核对上次提交")
            if not free:
                self.ack("free offer no longer visible; receipt unconfirmed")
            else:
                raise Stop("上次时短提交尚未核实，不重复领取")
            return
        if not free:
            self.progress.record("free_quick", "zero price not confirmed")
            log("skip", task="free_quick", reason="zero price not confirmed")
            return
        self.send("dig close quick_button", a, (808,566), extra=[(640,549,218,30)])
        self.confirm_quick()

    def confirm_quick(self):
        rule = "quick_prompt quick_submit"
        _, a = self.wait(rule)
        boxes = [(524,193,130,38), (780,193,135,38), (531,248,122,40), (789,248,126,40)]
        x, y, u, v = [self.v.read(a, b, line=True) for b in boxes]
        # Wide fields can return empty OCR for a lone zero. Check the entire
        # field for other digits before retrying with less white space.
        if not u and not v and a is not None:
            def single_zero(box):
                left, top, width, height = box
                field = a[top:top+height, left:left+width]
                rows, cols = (field.max(axis=2) < 180).nonzero()
                if not len(cols) or not 10 <= cols.max()-cols.min() <= 17:
                    return ""
                center = left + int((cols.min()+cols.max()) // 2)
                if not left+18 <= center <= left+width-18:
                    return ""
                value = self.v.read(a, (center-18, top+6, 36, 27), line=True)
                return "0" if value == "0" else ""

            u = single_zero(boxes[2])
            v = single_zero(boxes[3])
        if (x != y or u != v or not all(re.fullmatch(r"[0-9]+(?:,[0-9]{3})*(?:(?:\.[0-9]+)?K)?", n)
                                        for n in (x, u))):
            raise Stop("时短宝石余额无法确认")
        self.send(rule, a, (760,649), extra=[(333,188,612,105)], effect="free_quick")
        result, _ = self.wait(REWARD, "level rank", timeout=60)
        if result == "level rank":
            self.nav(result, (632,230), REWARD)
        self.ack("free_quick")
        self.nav(REWARD, (640,649), "dig close")

    def packs(self):
        self.nav(HOME + " shop_btn", (1205, 663), "sale shop_x")
        self.nav("sale shop_x", (580, 391), "shop pack house", animated=True)
        self.nav("shop pack house", (80, 275), "shop pack_on daily")
        prev = None
        for tab, x, button in (("daily", 0, ""), ("weekly", 567, "week_btn"),
                               ("monthly", 850, "month_btn")):
            page = "shop pack_on " + tab
            if prev:
                self.nav(prev + " " + button, (x, 127), page)
            prev = page
            if self.progress.done(tab) or self.progress.effect not in (None, tab):
                continue
            # Never treat a missing template as evidence that a pack is paid.
            # Tabs can appear well before their cards on a slow connection.
            for attempt in range(15):
                time.sleep(.5 if attempt < 3 else 1)
                _, a = self.wait(page)
                price = self.v.read(a, (304, 438, 96, 44), line=True)
                free = self.has(a, "free_card")
                if ((free and price == "無料") or
                        (not free and re.fullmatch(r"[1-9][0-9]{0,2}(?:,[0-9]{3})*", price))):
                    break
            else:
                raise Stop("礼包列表价格不明确，未操作 " + tab)
            if not free:
                if self.progress.effect == tab:
                    # A paid card can replace the free one. It doesn't prove delivery.
                    self.progress.resolve(tab, "unconfirmed: replaced by paid card")
                    log("unconfirmed", task=tab, reason="paid card, no retry")
                    continue
                self.progress.record(tab, dict(status="paid", price=price))
                log("skip", task=tab, reason="paid first card", price=price)
                continue
            # Open only a card with a positive price-label match. Never retry a buy.
            if self.v.read(a, (304, 438, 96, 44)) != "無料":
                raise Stop("列表价格不明确")
            self.send(page + " free_card", a, (350, 461))
            rule, a = self.wait("buy free buy_btn cancel")
            # Some clients report all dialog anchors before the opening
            # animation has settled. Re-read the contents after it finishes.
            time.sleep(.6)
            rule, a = self.wait(rule)
            price = (632, 402, 74, 44)
            item = (476, 123, 330, 38)
            name = self.v.read(a, item)
            cost = self.v.read(a, price)
            # Text detection can drop the small kana in the weekly title.
            # Retry the same title as one line, still requiring an exact match.
            if tab == "weekly" and not free_pack(tab, name, cost):
                name = self.v.read(a, item, line=True)
            if not free_pack(tab, name, cost):
                raise Stop("仅允许指定周期的免费礼包")
            self.reconcile(tab, False)
            self.send(rule, a, (757, 649), extra=[price, item], effect=tab)
            self.wait("bought items ok", timeout=60)
            self.ack(tab)
            self.nav("bought items ok", (640, 650), page)
        self.home(prev + " house")

    def quest(self):
        self.nav(HOME + " quest_btn", (770, 659), QUEST)

    def activity(self):
        if self.progress.done("dispatch"):
            return
        self.quest()
        self.nav(QUEST, (1081, 560), ACT)
        states = ("activity take", "activity dispatch", "activity take_off dispatch_off")
        rule, a = self.wait(*states)
        if rule == states[-1] or self.progress.pending:
            time.sleep(.5)
            rule, a = self.wait(*states)
            self.words(a, "activity")
        if rule == states[-1]:
            self.progress.record("activity", "in progress")
        self.reconcile("activity rewards", not self.has(a, "take"))
        self.reconcile("dispatch", rule == "activity take_off dispatch_off")
        if self.has(a, "take"):
            self.send(rule, a, (879, 648), effect="activity rewards")
            self.wait(REWARD, timeout=60)
            self.ack("activity rewards")
            self.nav(REWARD, (640, 649), ACT)
        rule, _ = self.wait("activity dispatch", "activity take_off dispatch_off")
        if rule == "activity dispatch":
            rule, a = self.nav(rule, (639, 651), "dispatch_check dispatch_ok")
            self.send(rule, a, (755, 649), effect="dispatch")
            self.wait("activity take_off dispatch_off", timeout=60)
            self.ack("dispatch")
            time.sleep(2)
        self.nav(ACT, (402, 649), QUEST)
        self.home(QUEST)

    def open_exercise(self):
        self.quest()
        destinations = ("exercise house", PREVIOUS_RANK)
        rule, _ = self.nav(QUEST + " exercise_btn", (1008, 433), *destinations,
                           DRILL_CHOICE, timeout=35)
        if rule == DRILL_CHOICE:
            # Limited-time combined drills add a chooser. Keep the normal mode.
            self.nav(DRILL_CHOICE, (460, 548), *destinations, timeout=35)

    def drills(self):
        verified = self.progress.data["verified"]
        played_before = sum(key.startswith("exercise:") for key in verified)
        plan = self.progress.data.get("observations", {}).get("circle_before")
        if plan is None or not (played_before or self.progress.pending):
            plan = self.check_drills()
            self.progress.record("circle_before", plan)
        need = plan["need"]
        if not need and not played_before and not self.progress.pending:
            log("skip", task="drills", reason="no outstanding Circle drill")
            return
        self.open_exercise()
        # Circle gates entry. Once inside, use all remaining daily attempts.
        played = played_before + self.exercise(5 - played_before)
        self.home("exercise house")
        if played:
            after = self.check_drills()
            self.progress.record("circle_after", after)
            if after["need"] > max(0, need-played):
                raise Stop("社团进度未按出击次数更新，禁止继续出击")
        if need > played:
            log("unavailable", task="drills", reason="no attempts left", missing=need-played)


def free_pack(tab, name, price):
    prefix = {"daily": "デイリー", "weekly": "ウィークリー", "monthly": "マンスリー"}
    return price == "無料" and name == prefix[tab] + "無料パック"
