"""Weekend Circle missions. One journalled action per verified counter increment."""
from datetime import datetime
import time

import circle_shop as shop
from circle_tasks import DAY, WEEK, DRAW, MAZE, TRADE, DRILL, find_card, stable_page
from free_ten import JST
import maze
from runner import Stop, log


def daily_steps(steps, now=None):
    if (now or datetime.now(JST)).weekday() >= 5:
        return steps
    return tuple(step for step in steps if step != "circle_weekly")


def spend(r, card, kind, tag):
    if kind == TRADE:
        page, box, price, action = shop.SHOP, shop.COINS, 5, shop.trade
    else:
        page, box, price, action = shop.GACHA, shop.TICKETS, 1, shop.draw
    card.challenge(r, kind)
    amount, _ = shop.balance(r, page, box)
    if r.progress.pending:
        if r.progress.data["observations"].get(tag) != amount:
            raise Stop("社团余额变动但周任务未推进，未重复扣费")
        r.reconcile(tag, False)
    if amount >= price:
        r.progress.record(tag, amount)
        action(r, amount, tag)
        after, _ = shop.balance(r, page, box)
        if after != amount - price:
            raise Stop("社团周任务实际扣费不符")
    back, _ = r.nav(page, (53, 35), WEEK, DAY, timeout=35)
    if back == DAY:
        r.circle_week()
    return amount >= price


def exercise(r, current, goal):
    """Use daily attempts only when the weekly card itself requests drills."""
    r.home(WEEK)
    r.open_exercise()
    played = r.exercise(min(goal-current, 5))
    r.home("exercise house")
    r.circle_day()
    r.circle_week()
    if played:
        _, (rows, _, _, _) = stable_page(r, WEEK)
        counts = [row.counts(DRILL) for row in rows if DRILL.fullmatch(row.title)]
        if counts != [(current+played, goal)]:
            raise Stop("社团周演习进度不符，停止出击")
    return played


def complete(r):
    p = r.progress
    r.circle_day()
    r.circle_week()
    blocked = set()
    for _ in range(64):
        if (p.effect or "").startswith("cw_claim:"):
            r.claim(WEEK, effect=p.effect)
        snapshot = stable_page(r, WEEK)
        image, (rows, first, total, bottom) = snapshot
        if total == 0:
            if p.pending:
                raise Stop("周任务已清空，有待核实的操作")
            p.record("circle_weekly", {"cleared": True})
            log("circle_weekly", cleared=True)
            r.home(WEEK)
            return
        p.record("circle_weekly", dict(cleared=False, first=first, count=total,
                                       visible=[vars(row) for row in rows]))
        if not p.pending and r.has(image, WEEK + " claim"):
            tag = f"cw_claim:{len(p.data['verified'])}"
            r.claim(WEEK, effect=tag)
            continue
        drills = [row.counts(DRILL) for row in rows if DRILL.fullmatch(row.title)]
        if (p.effect or "").startswith("exercise:"):
            exercise(r, *p.data["observations"]["cw_drill_before"])
            continue
        if not p.pending and len(drills) == 1 and "exercise" not in blocked:
            current, goal = drills[0]
            if current < goal:
                p.record("cw_drill_before", [current, goal])
                if not exercise(r, current, goal):
                    blocked.add("exercise")
                continue
        for name, kind in (("maze", MAZE), ("trade", TRADE), ("draw", DRAW)):
            if name in blocked or (p.effect and not p.effect.startswith(name + ":")):
                continue
            card = find_card(r, WEEK, kind, snapshot=snapshot if first == 0 and bottom else None)
            if not card:
                continue
            current, goal = card.row.counts(kind)
            tag = f"{name}:{current}"
            if p.effect == f"{name}:{current-1}":
                r.reconcile(p.effect, True)
                break
            if p.effect not in (None, tag) or p.done(tag) or current == goal:
                raise Stop("社团周任务计数与检查点不符")
            if goal > (20 if kind == MAZE else 10):
                raise Stop("未验证的周任务目标 " + card.row.title)
            if kind == MAZE:
                maze.enter(r, card, current, WEEK)
            elif not spend(r, card, kind, tag):
                blocked.add(name)
                log("insufficient", task=tag)
                continue
            receipt = find_card(r, WEEK, kind)
            if not receipt or receipt.row.counts(kind) != (current+1, goal):
                raise Stop("社团周任务进度未增加，停止重复操作")
            r.ack(receipt.row.progress)
            break
        else:
            if p.pending:
                raise Stop("周任务未能核实，禁止重试")
            log("circle_weekly", cleared=False, remaining=total, insufficient=sorted(blocked))
            r.home(WEEK)
            return
        time.sleep(.4)
    raise Stop("社团周任务步骤超限")
