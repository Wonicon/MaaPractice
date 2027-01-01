"""Four training skips. Reconcile each ticket colour separately on its own map."""
from functools import lru_cache
import re
import time

import cv2
import numpy as np

from tech_runtime import ASSETS, Stop, log
from vision import crop

# Entrance on the hub, selected tab's centre, pin crop within the old template.
COURSES = {
    "level": ((254, 382), 435, (58, 56, 56, 55)),
    "love": ((354, 134), 571, (54, 52, 56, 55)),
    "limit": ((896, 127), 708, (42, 59, 56, 55)),
    "skill": ((1094, 370), 844, (49, 58, 56, 55)),
}
TICKETS = (920, 23, 98, 30)
PROMPT = (454, 326, 370, 39)
REPEATS = (570, 329, 45, 32)
BACK = (58, 647)


@lru_cache(maxsize=None)
def _template(name):
    path = ASSETS / (name + ".png")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def _score(a, box, name, part=None):
    template = _template(name)
    if part:
        template = crop(template, part)
    return cv2.minMaxLoc(cv2.matchTemplate(
        crop(a, box), template, cv2.TM_CCOEFF_NORMED))[1]


def _colour(a, box, low, high):
    return cv2.countNonZero(cv2.inRange(crop(a, box), low, high))


def _stages(a):
    # The lower part of the old template includes the SAB rating. Match
    # the skull alone, then independently check the chosen stage's rating.
    head = _template("tech_quest_reinforce_passed")[4:53, 4:39]
    scores = cv2.matchTemplate(a[235:311], head, cv2.TM_CCOEFF_NORMED).max(axis=0)
    return tuple(int(x)+18 for x in np.flatnonzero(scores > .85)
                 if scores[x] == scores[max(0, x-16):x+17].max())


def _choose(stages, image):
    # Same Horizontal, index=-2 convention as the previous Maa pipeline.
    if len(stages) < 2 or any(not 232 <= r-l <= 246 for l, r in zip(stages, stages[1:])):
        raise Stop("强化关卡数量或排列异常")
    x = stages[-2]
    if _colour(image, (x-40, 316, 80, 25), (140, 0, 0), (255, 228, 100)) < 40:
        raise Stop("倒数第二个强化关卡未确认通关")
    return x, 281


def _layout(a):
    # Check both blue controls and the quantity badge. Use the same layout
    # for OCR and for input so a shifted + never becomes a sortie click.
    for cx, y, badge in ((1000, 670, 551), (968, 678, 559), (968, 657, 532)):
        if (all(_colour(a, (x-14, y-13, 28, 26), (175, 100, 0), (255, 220, 95)) > 330
                for x in (cx-53, cx+52))
                and _colour(a, (cx-30, badge, 61, 24), (75, 0, 175), (200, 90, 255)) > 275):
            return y, (cx-28, badge, 55, 22), (cx-32, y-5, 64, 25)
    return None


def match(name, image):
    if name == "tr_hub":
        # Daily mission toasts can obscure the two upper labels, but not the
        # pins themselves. Require all four pins close to their click points.
        return all(_score(image, (x-49, y-37, 98, 87), "tech_quest_reinforce_"+k, pin) > .85
                   for k, ((x, y), _, pin) in COURSES.items())
    if name.startswith("tr_map_"):
        _, x, _ = COURSES[name[len("tr_map_"):]]
        return (_colour(image, (x-48, 648, 96, 35), (75, 0, 205), (230, 70, 255)) > 1500
                and len(_stages(image)) >= 2)
    if name == "tr_prep":
        return (_layout(image) is not None
                and _score(image, (870, 529, 218, 136), "tech_quest_reinforce_skip") > .60
                and _score(image, (1060, 530, 200, 147), "tech_quest_prepare") > .70)
    if name == "tr_confirm":
        return (_score(image, (510, 95, 310, 105), "tech_quest_skip", (10, 5, 187, 35)) > .82
                and _score(image, (625, 525, 270, 75), "tech_quest_reinforce_ok") > .85)
    if name == "tr_result":
        return (_score(image, (425, 109, 435, 72), "tech_quest_skip_result", (30, 7, 340, 33)) > .83
                and _colour(image, (440, 540, 43, 43), (160, 144, 0), (255, 255, 110)) > 480)
    if name == "tr_short":
        return _score(image, (310, 150, 600, 300), "tech_quest_ticket_not_enough") > .84
    return False


def _number(text):
    if re.fullmatch(r"0|[1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3}", text):
        return int(text.replace(",", ""))
    return None


def _stable(r, rule, read):
    last = None
    for _ in range(6):
        _, a = r.wait(rule)
        value = read(a)
        if value is not None and value == last:
            return value, a
        last = value
        time.sleep(.2)
    raise Stop("强化余票、次数或关卡未稳定 " + rule)


def _balance(r, a):
    n = _number(r.read(a, TICKETS, line=True))
    if n == _number(r.read(a, (920, 22, 100, 31), line=True)):
        return n


def _map(r, a):
    balance = _balance(r, a)
    if balance is not None:
        return balance, _stages(a)


def _selector(r, a):
    y, badge, price = _layout(a)
    # The tiny 回 in this pink badge is sometimes read as 日. Require
    # the full skip question and an exact 2回 on the subsequent dialog.
    count = re.fullmatch(r"([12])[回日]分", r.read(a, badge, line=True))
    cost = _number(r.read(a, price, line=True))
    balance = _balance(r, a)
    if (count and cost and balance is not None
            and cost == _number(r.read(a, (price[0]-1, y-5, 65, 26), line=True))):
        return int(count[1]), cost, balance, y, badge, price


def _confirm_two(r, a):
    text = r.read(a, PROMPT, line=True)
    if (re.fullmatch(r"クエストを2回スキップしますか[?？]", text)
            and r.read(a, REPEATS, line=True) == "2回"):
        return 2


def _leave(r, page):
    r.nav("tr_prep", BACK, page)
    r.nav(page, BACK, "tr_hub")


def _recover(r, effect, now):
    p = r.progress
    session = p.pending.get("session")
    if p.effect != effect or not session or session == r.device.target.created:
        raise Stop("强化提交必须在新进程的对应关卡核对")
    record = p.data.get("observations", {}).get(effect, {})
    before, cost = record.get("before"), record.get("cost")
    if not isinstance(before, int) or not isinstance(cost, int) or not 0 < cost <= before:
        raise Stop("缺少强化提交前的票数记录")
    if now == before-cost:
        r.ack(dict(after=now, reconciled=True))
    elif now == before:
        p.resolve(effect, "unchanged", retry=True)
        log("training_unchanged", effect=effect, tickets=now)
    else:
        raise Stop("强化余票变化与检查点不符，停止重复提交")


def _sweep(r, page, effect, before):
    p = r.progress
    data, a = _stable(r, "tr_prep", lambda a: _selector(r, a))
    count, cost, current, y, badge, price = data
    if current != before:
        raise Stop("强化准备页与关卡页余票不一致")
    total = cost*2 if count == 1 else cost
    if total > before:
        p.record(effect, dict(before=before, cost=total, skipped="insufficient"))
        log("training_short", effect=effect, tickets=before, cost=total)
        _leave(r, page)
        return
    if count == 1:
        # Never retry the + button. Re-read both the badge and the total.
        r.send("tr_prep", a, (badge[0]+80, y), extra=(TICKETS, badge, price))
        time.sleep(.45)
        data, a = _stable(r, "tr_prep", lambda a: _selector(r, a))
        count, cost, current, y, badge, price = data
    if count != 2 or cost != total or current != before:
        raise Stop("强化两回的票数或费用异常")
    r.send("tr_prep", a, (badge[0]+28, y-58), extra=(TICKETS, badge, price))
    rule, a = r.wait("tr_short", "tr_confirm")
    if rule == "tr_short":
        r.nav(rule, (640, 493), "tr_prep")
        p.record(effect, dict(before=before, cost=total, skipped="insufficient"))
        _leave(r, page)
        return
    _, a = _stable(r, rule, lambda a: _confirm_two(r, a))
    p.record(effect, dict(before=before, cost=total, count=2))
    r.send(rule, a, (757, 565), effect=effect, extra=(PROMPT, REPEATS))
    finish_sweep(r, page, before, total)


def finish_sweep(r, page, before, total):
    # A sequence of mission toasts can have short gaps between banners.
    # Require a quiet interval before borrowing the mouse to close the result.
    r.wait("tr_result", timeout=40, settle=1.2)
    # Only close the receipt with its left button. The right button repeats.
    r.nav("tr_result", (534, 561), "tr_prep", page)
    r.nav("tr_prep", BACK, page)
    after, _ = _stable(r, page, lambda a: _balance(r, a))
    if after != before-total:
        raise Stop("强化结算后票数与预计消耗不符")
    r.ack(dict(after=after))
    r.nav(page, BACK, "tr_hub")


HARD = "training_title training_normal"
NORMAL_BUTTON = (1110, 638, 125, 42)


def train(r):
    """Start and finish at tr_hub. Never enter the shop or a manual battle."""
    p = r.progress
    r.wait("tr_hub")
    for course, (xy, _, _) in COURSES.items():
        effect, page = "train:" + course, "tr_map_" + course
        if p.done(effect) or p.data.get("observations", {}).get(effect, {}).get("skipped"):
            continue
        if p.effect and p.effect != effect:
            raise Stop("未核实的操作与当前强化类别不一致")
        # First loads can spend 15+ seconds entering a map before the category
        # tab slides into place, without displaying the global loading icon.
        r.nav("tr_hub", xy, page, HARD, animated=True, timeout=40)
        rule, a = r.wait(page, HARD, settle=.6)
        if rule == HARD:
            # A fresh HARD map has only one skull, with no eligible sweep.
            # Never change difficulty while reconciling a prior transaction.
            if (p.effect or len(_stages(a)) != 1
                    or r.read(a, NORMAL_BUTTON, line=True) != "NORMAL"):
                raise Stop("未核实强化 NORMAL 切换条件")
            r.send(HARD, a, (1150, 661), extra=(NORMAL_BUTTON,))
            r.wait(page, settle=.8)
        (before, stages), a = _stable(r, page, lambda a: _map(r, a))
        if p.effect:
            _recover(r, effect, before)
            if p.done(effect):
                r.nav(page, BACK, "tr_hub")
                continue
        if before == 0:
            p.record(effect, dict(before=0, skipped="insufficient"))
            r.nav(page, BACK, "tr_hub")
            continue
        xy = _choose(stages, a)
        # A tap during the map animation can be ignored. Retry navigation
        # promptly on the same map; wait() still extends actual loading.
        r.nav(page, xy, "tr_prep", timeout=12,
              extra=(TICKETS, (xy[0]-24, 259, 48, 81)))
        _sweep(r, page, effect, before)
