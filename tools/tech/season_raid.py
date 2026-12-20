"""Choose the highest open Season boss and spend only its blue event tickets."""
import time

from season import HUB, back_to_hub, locate, match, number, verify
from tech_runtime import Stop, log

ENTRY = HUB + " ev_raid_icon"
BOARD = "ev_raid ev_room ev_trade ev_ticket ev_minus ev_plus ev_challenge"
DECK = "ev_deck ev_room_create ev_quick"
BLOCKED = "ev_deck ev_blocked_room ev_blocked_quick ev_deck_back"
TEAM = (1110, 257, 109, 33)
TICKETS = (925, 18, 84, 30)
POWER = (924, 163, 94, 32)
COST = (1136, 628, 42, 30)
ROWS = tuple((184, 237+129*i, 93, 32) for i in range(4))
DECK_POWER = (1120, 222, 99, 34)
MULTIPLIER = (1078, 301, 98, 33)
QUICK = ((1110, 584, 139, 43), (1124, 625, 113, 36))


def tickets(r, a):
    # The OCR model loses single digits in a long blank prefix. Never crop
    # occupied leading digits from large balances.
    box = (965, 18, 49, 30) if a[21:45, 900:968].min() > 150 else TICKETS
    return number(r, a, box)


def inspect(r, a, ceiling=None):
    high, low = (number(r, a, box) for box in ROWS[:2])
    if not high > low > 0:
        raise Stop("活动团本档位顺序异常")
    locked = match(a, "top_lock")
    index = int(locked)
    expected = low if locked else high
    while ceiling is not None and expected >= ceiling:
        index += 1
        if index >= len(ROWS):
            raise Stop("当前队伍没有可核实的更低档位")
        lower = number(r, a, ROWS[index])
        if not 0 < lower < expected:
            raise Stop("回退档位排列异常")
        expected = lower
    power = number(r, a, POWER)
    if not 0 < power <= (low if locked else high):
        raise Stop("活动团本推荐战力不一致")
    return tickets(r, a), expected, power, number(r, a, COST), index


def highest(r, ceiling):
    read = lambda a: inspect(r, a, ceiling)
    (balance, target, power, cost, i), a = verify(r, BOARD, read)
    if target != power:
        r.send(BOARD, a, (172, 216+129*i), extra=(ROWS[i], POWER, (238, 194, 56, 60)))
        time.sleep(.95)
        (new, expected, power, cost, _), a = verify(r, BOARD, read)
        if (new, expected, power) != (balance, target, target):
            raise Stop("切换至最高可用活动团本失败")
    return balance, power, cost, a


RESULT = "ev_result ev_toboard"
BADGE = (1114, 497, 86, 31)
CHALLENGE = (1100, 544, 111, 60)


def maximum(r, balance, power, cost, a, ceiling=None):
    expected = min(balance, 20)
    if cost == 1 and expected > 1:
        r.send(BOARD, a, (1079, 634), extra=(TICKETS, POWER, COST))
        time.sleep(.55)
        (new, target, selected, cost, _), a = verify(r, BOARD, lambda a: inspect(r, a, ceiling))
        if (new, target, selected) != (balance, power, power):
            raise Stop("选票后目标或余票变化")
    if not expected or cost != expected:
        raise Stop("减号未选中可用的最大活动票数")
    if cost > 1 and r.read(a, BADGE, line=True) != f"報酬{cost}倍":
        raise Stop("挑战倍率核对失败")
    if r.read(a, CHALLENGE, line=True) != "挑戦":
        raise Stop("未确认挑战按钮")
    return cost, a


def fallback(r, power=None):
    (target, team), a = verify(r, BLOCKED, lambda a: (number(r, a, DECK_POWER), number(r, a, TEAM)))
    if (power is not None and power != target) or not 0 < team < target:
        raise Stop("无法确认匹配按钮变灰的原因")
    r.send(BLOCKED, a, (60, 667), extra=(DECK_POWER, TEAM))
    r.wait(BOARD, timeout=45)
    r.progress.record("blocked", dict(target=target, team=team))
    log("season_fallback", power=target, team=team)
    return target


def queue(r, balance, power, cost, a):
    # Challenge only opens the deck. Quick match is the single submission.
    r.send(BOARD, a, (1155, 572), extra=(TICKETS, POWER, COST, CHALLENGE))
    r.wait(DECK, BLOCKED, timeout=50)
    time.sleep(.8)
    rule, a = r.wait(DECK, BLOCKED)
    if rule == BLOCKED:
        return fallback(r, power)
    match_deck(r, a, balance, power, cost)


def match_deck(r, a, balance, power, cost):
    if (number(r, a, DECK_POWER) != power or
            "".join(r.read(a, box, line=True) for box in QUICK) != "クイックマッチ"):
        raise Stop("活动编队或匹配档位不符")
    if cost > 1 and r.read(a, MULTIPLIER, line=True) != f"報酬{cost}倍":
        raise Stop("活动编队倍率不符")
    key = f"season_raid_{balance}"
    r.progress.record(key, dict(before=balance, power=power, cost=cost))
    r.send(DECK, a, (1176, 620), effect=key, extra=(DECK_POWER, MULTIPLIER, *QUICK))
    return_to_board(r)


def return_to_board(r):
    r.wait(RESULT, timeout=420)
    # The button template matches while the result panel is still fading in.
    time.sleep(1.2)
    _, result = r.wait(RESULT, timeout=15)
    _, (x, y) = locate(result, "toboard")
    r.send(RESULT, result, (x, y), extra=((x-85, y-20, 170, 40),))
    r.wait(BOARD, timeout=50)


def reconcile(r):
    p = r.progress
    prev = p.data.get("observations", {}).get(p.effect, {})
    if not p.effect.startswith("season_raid_") or not prev:
        raise Stop("活动出击记录不匹配")
    now, _ = verify(r, BOARD, lambda a: tickets(r, a))
    if now != prev["before"]-prev["cost"]:
        raise Stop("活动票余额与上次出击不符，停止匹配")
    r.ack(dict(after=now))
    return now


def battles(r, ceiling=None):
    last = None
    while True:
        if r.progress.pending:
            last = reconcile(r)
        now, _ = verify(r, BOARD, lambda a: tickets(r, a))
        if last is not None and now != last:
            raise Stop("活动票余额发生变化，停止出击")
        if now == 0:
            r.progress.record("raid_end", now)
            back_to_hub(r, BOARD, (60, 648))
            return
        balance, power, cost, a = highest(r, ceiling)
        if balance != now:
            raise Stop("选择档位时活动余票发生变化")
        cost, a = maximum(r, now, power, cost, a, ceiling)
        blocked = queue(r, now, power, cost, a)
        if blocked:
            ceiling = blocked
            last = now


def raid(r):
    _, a = r.wait(ENTRY)
    if match(a, "raid_lock"):
        raise Stop("活动团本仍未解锁")
    r.send(ENTRY, a, (1032, 515), extra=((1059, 444, 33, 40),))
    r.wait(BOARD, timeout=50)
    battles(r)
