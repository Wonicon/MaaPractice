"""Circle-gated maze exploration. The whole attempt stays pending until its receipt."""
import re
import time

import cv2

from circle_tasks import DAY, WEEK, MAZE, find_card
from runner import Stop, Unsent, WaitExpired, log
from vision import crop

START = "maze maze_start house"
FORMATION = "maze_formation maze_team house"
ENTRY_REWARD = "received ok"
GET = "relic_get relic_x"
ROUTE = "route route_btn maze_relic_header"
PICK = "relic_choice maze_relic_header"
REPORT = "report next"
LEAVE = "maze_leave explore_status"
RESULT = "maze_result maze_result_next"
TUNE = "tune tune_ore tune_done"
EVENT_GET = "event_relic_get relic_x"
ACTIVE = (GET, EVENT_GET, RESULT, REPORT, ROUTE, PICK, LEAVE, TUNE, "event_options", "event_next")
ORE = (1152, 41, 100, 30)
RATE = (1144, 110, 74, 34)
FLOOR = (140, 15, 112, 50)
DAILY = TUNE + " tune_daily"
TABS = (("tune_u", 704, 50), ("tune_d", 553, 40),
        ("tune_s2", 397, 30), ("tune_s1", 245, 20))


def balance(r, image):
    # Right-aligned zero has very little ink. Tighten the OCR box around
    # all digits, without ever interpreting the absence of ink as zero.
    mask = cv2.inRange(crop(image, ORE), (0, 0, 0), (142, 142, 142))
    x, y, w, h = cv2.boundingRect(mask)
    if not 10 <= h <= 24 or not 4 <= w <= 85:
        raise Stop("未找到矿石数量")
    box = (ORE[0]+x-7, ORE[1]+y-6, w+14, h+12)
    return r.integer(image, box, (1172, 36, 86, 42))


def ore_state(r):
    previous = None
    for _ in range(6):
        time.sleep(.35)
        _, a = r.wait(TUNE)
        try:
            amount = balance(r, a)
        except Stop:
            previous = None
            continue
        if previous == amount:
            return amount, a
        previous = amount
    raise Stop("迷宫矿石数无法核对")


def spend(r, source, a, point, price_box, before, cost):
    if not 0 < cost <= before or not r.has(a, source):
        raise Stop("迷宫矿石不足或商品不符")
    # This is a sub-operation inside an already journaled exploration.
    r.progress.record("ore_pending", dict(before=before, cost=cost, source=source))
    r.send(source, a, point, extra=[ORE, price_box])
    for _ in range(5):
        amount, a = ore_state(r)
        if amount == before-cost:
            r.progress.record("ore_pending", None)
            log("ore", before=before, cost=cost, remaining=amount)
            return amount, a
        if amount != before:
            raise Stop("矿石余额异常，停止兑换")
        time.sleep(1)
    raise WaitExpired("未确认矿石扣减，重登后核实")


def tune(r):
    """Spend only the purple ore of this run. Never confirm a disposal dialog."""
    amount, a = ore_state(r)
    pending = r.progress.data.get("observations", {}).get("ore_pending")
    if pending:
        if amount not in (pending["before"], pending["before"]-pending["cost"]):
            raise Stop("恢复时发现矿石余额不符")
        r.progress.record("ore_pending", None)
    for _ in range(4):
        if not amount or r.has(a, "tune_max"):
            break
        if r.v.read(a, RATE, line=True) not in ("×1", "×10", "x1", "x10"):
            raise Stop("无法确认迷宫强化倍率")
        r.send(TUNE + " tune_rate", a, (1238, 125), extra=[RATE])
        time.sleep(.6)
        _, a = r.wait(TUNE)
    if amount and not r.has(a, "tune_max"):
        raise Stop("未切换至最大倍率")
    if amount and r.has(a, "tune_daily"):
        for tab, x, unit in TABS:
            if amount < unit:
                continue
            if not r.has(a, tab):
                r.nav(DAILY + " tune_max " + tab + "_btn", (x, 123),
                      DAILY + " tune_max " + tab)
            amount, a = ore_state(r)
            source = DAILY + " tune_max " + tab + " tune_price tune_buy"
            if not r.has(a, source):
                continue  # Item sold out or unavailable in this area.
            box = (550, 235, 109, 33)
            cost = r.integer(a, box)
            if cost % unit:
                raise Stop("强化商店单价与预期不符")
            amount, a = spend(r, source, a, (596, 218), box, amount, cost)
    if amount:
        if not r.has(a, "tune_art_on"):
            r.nav(TUNE + " tune_max tune_art_btn", (76, 487), TUNE + " tune_art_on")
        base = TUNE + " tune_max tune_art_on art_physical art_attack"
        for _ in range(4):
            amount, a = ore_state(r)
            if not amount:
                break
            # At the level threshold the same slot offers 最大強化 for only
            # part of the balance. Re-read its button and cost after leveling.
            source = base + " art_upgrade art_upgrade_ore"
            if not r.has(a, source):
                source = base + " art_insert art_ore"
            if not r.has(a, source):
                raise Stop("未确认物理攻击力投入，保留迷宫现场")
            box = (1103, 231, 55, 36)
            cost = r.integer(a, box)
            amount, a = spend(r, source, a, (1117, 219), box, amount, cost)
            if not amount:
                break
    if amount:
        raise Stop("仍有可用矿石，拒绝丢弃")
    r.nav(TUNE, (1150, 664), START, extra=[ORE], timeout=40)


def choice(r, a):
    # The vertical positions of one and two-choice events differ by 30 px.
    for y in r.v.event_options(a):
        roi = (608, y-22, 527, 43)
        label = r.v.read(a, roi)
        if label and not re.search(r"購入|消費|ジェム|支払|交換|鉱|売却|捧げ|失う|渡す", label):
            log("maze_choice", text=label)
            return (1090, y), [roi, (1167, y-38, 98, 88)]
    raise Stop("未能确认迷宫事件选项")


def travel(r):
    if not (r.progress.effect or "").startswith("maze:"):
        raise Stop("没有在途的探索，未操作")
    unsent = 0
    for _ in range(75):
        rule, a = r.wait(*ACTIVE, timeout=180)
        if rule == TUNE:
            tune(r)
            return
        if r.has(a, "score"):
            raise Stop("识别到演习结算，禁止按迷宫操作")
        extra = []
        if rule in (ROUTE, PICK):
            floor = r.v.read(a, FLOOR, line=True)
            if not re.fullmatch(r"(?:[0-9]|10)/10", floor):
                time.sleep(.5)
                continue
            extra.append(FLOOR)
            r.progress.record("maze_floor", floor)
            xy = (1152, 659) if rule == ROUTE else (275, 275)
        elif rule == "event_options":
            # SELECT can appear before the labels and the other rows slide in.
            time.sleep(.8)
            a = r.device.capture()
            if not r.has(a, rule):
                continue
            xy, extra = choice(r, a)
        else:
            xy = {GET: (1236, 43), EVENT_GET: (1236, 43), REPORT: (1156, 664), RESULT: (1142, 679),
                  LEAVE: (1144, 668), "event_next": (1150, 664)}[rule]
        # All transitions below are local to a running maze. A missed legacy
        # click can be retried only if the same underlying panel is still there.
        for attempt in range(2):
            try:
                r.send(rule, a, xy, extra=extra)
            except Unsent:
                if unsent >= 2:
                    raise
                # No input was submitted. Re-evaluate the entire page, including
                # any relic overlay that appeared above the event's Next button.
                unsent += 1
                time.sleep(.6)
                break
            unsent = 0
            until = time.monotonic()+10
            while time.monotonic() < until:
                time.sleep(.3)
                current = r.device.capture()
                if not r.has(current, rule):
                    break
            else:
                if attempt:
                    raise WaitExpired("迷宫页面未跳转 " + rule)
                log("navigation_retry", rule=rule)
                continue
            break
    raise Stop("探索步骤达到上限")


def enter(r, card, current, page=DAY):
    effect = f"maze:{current}"
    card.challenge(r, MAZE)
    rule, a = r.wait(START, ENTRY_REWARD, *ACTIVE, timeout=50)
    # The server can credit the previous run before its result screen
    # is dismissed. Finish that receipt only, without claiming a new run.
    previous = f"maze:{current-1}"
    if (rule == RESULT and current > 0 and not r.progress.pending
            and r.progress.data["verified"].get(previous) == "verified on re-entry"
            and r.progress.data.get("interrupted", {}).get("last_ui") == REPORT):
        r.nav(RESULT, (1142, 679), TUNE, timeout=45)
        tune(r)
        rule, a = r.wait(START)
    # The daily reward can cover START after the first frame but before
    # the guarded click. Accept it on both sides of the transition.
    for _ in range(4):
        if rule == ENTRY_REWARD:
            rule, a = r.nav(rule, (640, 649), START, FORMATION, timeout=40)
        elif rule == START:
            rule, a = r.nav(START, (1140, 594), FORMATION, ENTRY_REWARD, timeout=40)
        else:
            break
    if rule in (START, ENTRY_REWARD):
        raise WaitExpired("迷宫入口奖励未关闭")
    if rule == FORMATION:
        area = (705, 140, 157, 42)
        if not re.fullmatch(r"エリア[0-9]+", r.v.read(a, area, line=True)):
            raise Stop("未确认迷宫区域")
        if r.progress.pending:
            r.reconcile(effect, False)
        r.send(FORMATION, a, (1161, 676), extra=[area], effect=effect)
    elif r.progress.effect != effect:
        raise Stop("非本次任务启动的探索，不接管")
    finish_run(r, page)


def finish_run(r, page=DAY):
    travel(r)
    back, _ = r.nav(START, (48, 34), DAY, page, timeout=35)
    if back == DAY and page == WEEK:
        r.circle_week()
    elif back == DAY and page != DAY:
        raise Stop("未回到活动任务页")


def verify_run(r, current, page=DAY):
    receipt = find_card(r, page, MAZE)
    if receipt is None or receipt.row.counts(MAZE)[0] != current+1:
        raise Stop("社团探索进度未增加，停止重复出发")
    r.ack(receipt.row.progress)


def resume_active(r):
    # Only continue a known in-run screen in the original Unity session.
    p = r.progress
    import event_tasks
    task = p.queue[0] if p.queue else None
    page = {"circle_weekly": WEEK, "maze": DAY, "event": event_tasks.PANEL}.get(task)
    limit = {"circle_weekly": 20, "maze": 5, "event": p.data.get("observations", {}).get("event_maze_goal", 0)}
    match = re.fullmatch(r"maze:([0-9]{1,2})", p.effect or "")
    if (not match or not page or int(match[1]) >= limit[task]
            or p.pending.get("session") != r.device.target.created
            or p.data.get("observations", {}).get("ore_pending")):
        return False
    a = r.device.capture()
    if not any(r.has(a, rule) for rule in ACTIVE):
        return False
    log("maze_resume", effect=p.effect)
    finish_run(r, page)
    if task == "event":
        event_tasks.verify_maze(r, int(match[1]), event_tasks.load())
    else:
        verify_run(r, int(match[1]), page)
    r.home(page)
    return True


def complete(r):
    """Claim each newly exposed daily tier and verify server credit after each run."""
    r.circle_day()
    for _ in range(12):
        pending = r.progress.effect
        if pending and pending.startswith("maze_reward_"):
            r.claim(DAY, effect=pending)
        card = find_card(r, DAY, MAZE)
        if card is None:
            if r.progress.pending:
                raise Stop("缺少迷宫收据，未重发")
            r.progress.record("maze_daily", "not_listed")
            r.home(DAY)
            return
        current, goal = card.row.counts(MAZE)
        if goal > 5:
            raise Stop("出现未支持的迷宫日任务档位")
        if r.progress.pending and r.progress.effect == f"maze:{current-1}":
            r.reconcile(r.progress.effect, True)
        if current == goal:
            tag = f"maze_reward_{goal}"
            if r.progress.done(tag):
                raise Stop("同一档迷宫任务仍然可领取")
            r.claim(DAY, effect=tag)
            continue
        if r.progress.done(f"maze:{current}"):
            raise Stop("上次探索已确认，禁止重复出发")
        r.progress.record("maze_before", card.row.progress)
        enter(r, card, current)
        verify_run(r, current)
    raise Stop("迷宫日任务未收敛")
