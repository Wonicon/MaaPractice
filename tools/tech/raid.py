"""A single raid. Verify the selected encounter and cost before matching."""
import re
import time

from tech_runtime import NETWORK, TITLE, Disconnected, Stop, log
from tech_tasks import RAID_MENU

LIST = "raid_ticket raid_house raid_challenge"
SELECTED = LIST+" power85 cost3"
BEGINNER = LIST+" raid_lock power25 cost1"
INTERMEDIATE = LIST+" raid_lock power50 cost2"
TIERS = {85000: (SELECTED, 3), 50000: (INTERMEDIATE, 2), 25000: (BEGINNER, 1)}
ROW = (175, 367, 98, 32)
BALANCE = (900, 17, 124, 32)
POWER = (925, 162, 95, 33)
COST = (1123, 628, 67, 32)
CHALLENGE = (1104, 542, 107, 63)
PREP = "quick create_room strength85"
RESULT = "result_home ev_result ev_toboard"
ROOM_POWER = (1120, 222, 99, 34)
QUICK = ((1109, 582, 140, 46), (1120, 622, 117, 41))


def balance(r, a):
    text = r.read(a, BALANCE, line=True)
    if not text:
        # Keep the entire number field. Short balances can need vertical padding.
        text = r.read(a, (900, 14, 127, 40), line=True)
    if not re.fullmatch(r"\d{1,5}|\d{1,2},\d{3}", text):
        raise Stop("团本余票无法确认")
    return int(text.replace(",", ""))


def verify(r, power):
    rule, cost = TIERS[power]
    previous = None
    for _ in range(3):
        _, a = r.wait(rule)
        fields = tuple(r.read(a, rect, line=True) for rect in (POWER, COST, CHALLENGE))
        n = balance(r, a)
        if fields != (f"{power:,}", str(cost), "挑戦"):
            raise Stop("团本推荐战力、默认消耗或挑战按钮不符")
        if n == previous:
            return n, a
        previous = n
        time.sleep(.35)
    raise Stop("团本余票不稳定")


def open_list(r):
    r.nav("home quest_btn", (724, 668), RAID_MENU, timeout=45)
    r.nav(RAID_MENU, (1158, 54), LIST, timeout=50)
    rule, a = r.wait(BEGINNER, INTERMEDIATE, SELECTED, LIST+" tier85", LIST, settle=.5)
    for power in (25000, 50000):
        if rule == TIERS[power][0] and r.read(a, ROW, line=True) == f"{power:,}":
            return power
    if rule != SELECTED:
        if not r.has(a, "tier85") or r.read(a, ROW, line=True) != "85,000":
            # Use a known element with an unlocked second row.
            r.nav(LIST+" flower", (150, 107), LIST+" tier85")
        _, a = r.wait(LIST+" tier85")
        if r.read(a, ROW, line=True) != "85,000":
            raise Stop("列表中未确认 85,000 档")
        r.nav(LIST+" tier85", (216, 381), SELECTED, extra=(ROW,))
    return 85000


def challenge(r, power=85000):
    p = r.progress
    if p.queue[:1] != ["raid"] or p.done("raid") or p.pending:
        raise Stop("已提交或当前不在团本任务，禁止重复挑战")
    rule, cost = TIERS[power]
    n, a = verify(r, power)
    if n < cost:
        p.record("raid", "insufficient tickets")
        r.nav(LIST, (138, 647), "home")
        return False
    p.record("raid", dict(before=n, cost=cost, power=power))
    r.send(rule, a, (1157, 571), extra=(POWER, COST, CHALLENGE, BALANCE), effect="raid")
    return True


def valid_tier(info):
    return info.get("power") in TIERS and TIERS[info["power"]][1] == info.get("cost")


def quick_match(r):
    p = r.progress
    info = p.data["observations"]["raid"]
    if (p.effect != "raid" or p.pending["session"] != r.device.target.created
            or info.get("matching") or not valid_tier(info)):
        raise Stop("缺少本次挑战记录或已匹配")
    rule = PREP if info["power"] == 85000 else "quick create_room"
    # The quick-match sprite can already match while it is sliding into place.
    _, a = r.wait(rule, timeout=45, settle=.8)
    if (r.read(a, ROOM_POWER, line=True) != f"{info['power']:,}"
            or "".join(r.read(a, rect, line=True) for rect in QUICK) != "クイックマッチ"):
        raise Stop("匹配档位或按钮复核失败")
    # Keep the same pending operation across the challenge and match screens.
    p.record("raid", dict(info, matching=True))
    r.send(rule, a, (1179, 622), extra=(ROOM_POWER, *QUICK))


def return_home(r):
    r.nav(LIST, (138, 648), "home", timeout=45)


def check_debit(r):
    p = r.progress
    info = p.data["observations"]["raid"]
    if (p.effect != "raid" or not valid_tier(info)):
        raise Stop("团本提交与检查点不符")
    # The board can briefly show a placeholder balance before LOADING.
    _, a = r.wait(LIST, settle=2)
    count = balance(r, a)
    time.sleep(.4)
    if count != balance(r, r.wait(LIST)[1]):
        raise Stop("重读团本余票不一致")
    if count == info["before"] - info["cost"]:
        r.ack(dict(after=count, result="settled" if info.get("result") else "debit only"))
    else:
        r.ack(dict(after=count, result="unconfirmed"))
        log("skipped", task="raid", reason="无法确认票耗，本轮不再出击")
    return_home(r)


def raid(r):
    p = r.progress
    if p.done("raid"):
        return
    if p.effect:
        # Re-enter only to look up the balance. Never send a second challenge,
        # even if the result screen was interrupted before the debit settled.
        if p.effect != "raid" or p.pending["session"] == r.device.target.created:
            raise Stop("重登后才能确认团本票耗")
        return reconcile(r)
    power = open_list(r)
    if not challenge(r, power):
        return
    try:
        quick_match(r)
        finish_battle(r)
    except Disconnected:
        if p.effect != "raid" or p.pending["session"] != r.device.target.created:
            raise
        # The server requires a title login. Never re-submit the match.
        _, frame = r.wait(NETWORK, timeout=3, extend_loading=False)
        log("raid_reconnect")
        r.send(NETWORK, frame, (943, 250))
        r.wait(TITLE, timeout=65)
        r.lobby(startup=True)
        reconcile(r)


def reconcile(r):
    r.nav("home quest_btn", (724, 668), RAID_MENU, timeout=45)
    r.nav(RAID_MENU, (1158, 54), LIST, timeout=50)
    check_debit(r)


def finish_battle(r):
    result, _ = r.wait(RESULT, "result_home rematch", timeout=360, settle=2.5)
    finish_result(r, result)


def finish_result(r, result):
    p = r.progress
    if (p.effect != "raid" or p.pending["session"] != r.device.target.created
            or not p.data["observations"]["raid"].get("matching")):
        raise Stop("未确认当前进程的团本匹配记录")
    p.record("raid", dict(p.data["observations"]["raid"], result=True))
    if result == RESULT:
        r.nav(result, (1040, 623), LIST, timeout=50)
        check_debit(r)
        return
    r.nav(result, (141, 641), "home", timeout=50)
    r.nav("home quest_btn", (724, 668), RAID_MENU, timeout=45)
    r.nav(RAID_MENU, (1158, 54), LIST, timeout=50)
    check_debit(r)
