"""A single raid. Verify the selected encounter and cost before matching."""
import re
import time

from tech_runtime import Stop, log
from tech_tasks import RAID_MENU

LIST = "raid_ticket raid_house raid_challenge"
SELECTED = LIST+" power85 cost3"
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
    if not re.fullmatch(r"\d{1,5}|\d{1,2},\d{3}", text):
        raise Stop("团本余票无法确认")
    return int(text.replace(",", ""))


def verify(r):
    previous = None
    for _ in range(3):
        _, a = r.wait(SELECTED)
        fields = tuple(r.read(a, rect, line=True) for rect in (POWER, COST, CHALLENGE))
        n = balance(r, a)
        if fields != ("85,000", "3", "挑戦"):
            raise Stop("团本推荐战力、默认消耗或挑战按钮不符")
        if n == previous:
            return n, a
        previous = n
        time.sleep(.35)
    raise Stop("团本余票不稳定")


def open_list(r):
    r.nav("home quest_btn", (724, 668), RAID_MENU, timeout=45)
    r.nav(RAID_MENU, (1158, 54), LIST, timeout=50)
    rule, a = r.wait(SELECTED, LIST+" tier85", LIST)
    if rule != SELECTED:
        if not r.has(a, "tier85") or r.read(a, ROW, line=True) != "85,000":
            # Use a known element with an unlocked second row.
            r.nav(LIST+" flower", (150, 107), LIST+" tier85")
        _, a = r.wait(LIST+" tier85")
        if r.read(a, ROW, line=True) != "85,000":
            raise Stop("列表中未确认 85,000 档")
        r.nav(LIST+" tier85", (216, 381), SELECTED, extra=(ROW,))


def challenge(r):
    p = r.progress
    if p.queue[:1] != ["raid"] or p.done("raid") or p.pending:
        raise Stop("已提交或当前不在团本任务，禁止重复挑战")
    n, a = verify(r)
    if n < 3:
        p.record("raid", "insufficient tickets")
        r.nav(LIST, (138, 647), "home")
        return False
    p.record("raid", dict(before=n, cost=3, power=85000))
    r.send(SELECTED, a, (1157, 571), extra=(POWER, COST, CHALLENGE, BALANCE), effect="raid")
    return True


def quick_match(r):
    p = r.progress
    info = p.data["observations"]["raid"]
    if (p.effect != "raid" or p.pending["session"] != r.device.target.created
            or info.get("matching") or info.get("cost") != 3 or info.get("power") != 85000):
        raise Stop("缺少本次挑战记录或已匹配")
    _, a = r.wait(PREP, timeout=45)
    if (r.read(a, ROOM_POWER, line=True) != "85,000"
            or "".join(r.read(a, rect, line=True) for rect in QUICK) != "クイックマッチ"):
        raise Stop("匹配档位或按钮复核失败")
    # Keep the same pending operation across the challenge and match screens.
    p.record("raid", dict(info, matching=True))
    r.send(PREP, a, (1179, 622), extra=(ROOM_POWER, *QUICK))


def return_home(r):
    r.nav(LIST, (138, 648), "home", timeout=45)


def check_debit(r):
    p = r.progress
    info = p.data["observations"]["raid"]
    if (p.effect != "raid" or info["cost"] != 3 or info["power"] != 85000):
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
        r.nav("home quest_btn", (724, 668), RAID_MENU, timeout=45)
        r.nav(RAID_MENU, (1158, 54), LIST, timeout=50)
        check_debit(r)
        return
    open_list(r)
    if not challenge(r):
        return
    quick_match(r)
    finish_battle(r)


def finish_battle(r):
    result, _ = r.wait(RESULT, "result_home rematch", timeout=360)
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
