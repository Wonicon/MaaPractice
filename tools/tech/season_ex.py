"""Solo EX battles on the two-element Season Event hub."""
import re
import time
import unicodedata

import cv2

from season import FINAL, HUB, back_to_hub, locate, next_stage, number, template, verify
from tech_runtime import Stop, log

ENTRY = HUB + " ev_ex_left ev_ex_right"
BOARD = "ev_story_back ev_story_home ev_ex_map"
DECK = "ev_deck_back ev_ex_pass ev_ex_cost ev_ex_start ev_ex_name ev_ex_ranks"
BALANCE = (925, 21, 89, 33)
NAME = (849, 90, 156, 33)
POWER = (1120, 222, 109, 32)
TEAM = (1120, 258, 109, 32)
BEFORE = (1109, 664, 58, 26)
AFTER = (1189, 664, 60, 26)


def stage(r, a, box):
    text = unicodedata.normalize("NFKC", r.read(a, box, line=True))
    m = re.fullmatch(r"E[X×]バトル([1-9]\d?)", text)
    if not m:
        raise Stop(f"无法核实 EX 关卡 {text!r}")
    return int(m[1])


def tickets(r, a):
    if a[23:50, 892:960].min() > 150:
        return number(r, a, (959, 21, 58, 33))
    return number(r, a, BALANCE)


def inspect(r, a):
    n = stage(r, a, NAME)
    balance = tickets(r, a)
    power, team = (number(r, a, b) for b in (POWER, TEAM))
    before, after = (number(r, a, b) for b in (BEFORE, AFTER))
    if not (balance == before and before-after == 1
            and r.read(a, (1120, 593, 122, 49), line=True) == "出撃"):
        raise Stop("EX 入场券扣除数量或出击按钮不符")
    return n, balance, power, team


def launch(r, lane, values, a):
    n, before, power, team = values
    key = f"season_ex_{lane}_{n}"
    r.progress.record(key, dict(before=before, stage=n, lane=lane, power=power, team=team))
    r.send(DECK, a, (1181, 618), effect=key, extra=(NAME, BALANCE, POWER, TEAM, BEFORE, AFTER))


RESULT = "ev_result ev_ex_onward"


def reconcile(r, lane, stage_no, now):
    p = r.progress
    previous = p.data["observations"][p.effect]
    if (previous["lane"] != lane or stage_no != previous["stage"]+1
            or now - previous["before"] not in (-1, 9)):
        raise Stop("EX 首通后的关卡或活动票不符，不重复出击")
    r.ack(dict(after=now, reward=now-previous["before"]+1))


SWEEP = DECK + " tr_prep"
BADGE = (972, 551, 55, 22)
COST = (968, 665, 64, 25)
SKIP = (942, 592, 112, 42)


def selector(r, a):
    try:
        count = number(r, a, COST)
    except Stop:
        # A lone digit such as 8 can disappear in the wider crop.
        count = number(r, a, (978, 665, 43, 26))
    badge = unicodedata.normalize("NFKC", r.read(a, BADGE, line=True))
    if not badge and count < 10:
        badge = unicodedata.normalize("NFKC", r.read(a, (978, 552, 45, 21), line=True))
    before = tickets(r, a)
    if (not 0 < count <= 50 or badge not in (f"{count}回分", f"{count}日分")
            or r.read(a, SKIP, line=True) != "スキップ"):
        raise Stop(f"EX 扫荡次数与消耗不符 {badge}, {count}, {before}")
    return stage(r, a, NAME), before, count


def submit(r, lane, n, before, cost):
    from training import PROMPT, REPEATS

    def question(a):
        return (unicodedata.normalize("NFKC", r.read(a, PROMPT, line=True)),
                r.read(a, REPEATS, line=True))

    text, a = verify(r, "tr_confirm", question)
    if not 0 < cost <= min(50, before) or text != (f"クエストを{cost}回スキップしますか?", f"{cost}回"):
        raise Stop(f"EX 扫荡确认次数不符 {text}")
    phase = "bonus" if r.progress.data["observations"].get("finished_ex") else "skip"
    key = f"season_ex_{phase}_{lane}_{n}_{before}"
    r.progress.record(key, dict(lane=lane, stage=n, before=before, cost=cost))
    r.send("tr_confirm", a, (757, 565), effect=key, extra=(PROMPT, REPEATS))
    r.wait("tr_result", timeout=50, settle=1.2)
    r.nav("tr_result", (534, 561), DECK)
    time.sleep(.9)
    return check_skip(r, lane)


def check_skip(r, lane):
    p = r.progress
    info = p.data["observations"][p.effect]
    (n, now), _ = verify(r, DECK, lambda a: (stage(r, a, NAME), tickets(r, a)))
    if ((lane, n) != (info["lane"], info["stage"])
            or now != info["before"]-info["cost"]):
        raise Stop("EX 扫荡关卡或余额异常，不重复提交")
    r.ack(dict(after=now, count=info["cost"]))
    return now


def sweep(r, lane, n, balance):
    guards = (NAME, BALANCE, BADGE, COST)
    while balance:
        read = lambda a: selector(r, a)
        values, a = verify(r, SWEEP, read)
        target = min(50, balance)
        for _ in range(50):
            if values[:2] != (n, balance):
                raise Stop("EX 扫荡关卡或余额变化")
            count = values[2]
            if count == target:
                break
            # Minus wraps 1 to 50, regardless of the remaining tickets.
            down = count > target or (count == 1 and target > 26)
            r.send(SWEEP, a, (947 if down else 1052, 670), extra=guards)
            time.sleep(.28)
            _, a = r.wait(SWEEP)
            values = read(a)
            if values[2] != (50 if count == 1 and down else count+(-1 if down else 1)):
                raise Stop("EX 调整扫荡次数未生效")
        values, a = verify(r, SWEEP, read)
        if values != (n, balance, target):
            raise Stop(f"EX 扫荡上限或关卡变化 {values}")
        r.send(SWEEP, a, (1000, 614), extra=guards)
        time.sleep(.6)
        balance = submit(r, lane, *values)
    r.progress.record("ex_end", dict(lane=lane, stage=n, tickets=0))


def available(a, lane):
    x = 1033+159*lane
    if locate(a, "raid_lock", (x+22, 440, 41, 48))[0] >= .75:
        return False
    box = x-48, 484, 96, 63
    if locate(a, "ex_icon", box)[0] < .83:
        raise Stop("EX 入口不符")
    return bool(a[491:543, x-39:x+37].mean() > 145)


def open_board(r, lane):
    _, a = r.wait(ENTRY)
    if not available(a, lane):
        return False
    x = 1033+159*lane
    r.nav(ENTRY, (x, 515), BOARD, extra=((x+22, 440, 41, 48),))
    time.sleep(2)
    return True


def cleared(r, a):
    """Only a pink S under an unlocked boss qualifies. A/B alone leave Skip locked."""
    result = {}
    icon = template("boss")
    scores = cv2.matchTemplate(a[245:314], icon, cv2.TM_CCOEFF_NORMED)
    for x, _, w, _, _ in cv2.connectedComponentsWithStats((scores > .84).astype("uint8"))[2][1:]:
        cx = int(x+w//2)+icon.shape[1]//2+1
        if not 70 <= cx <= 1210:
            continue
        pink = cv2.inRange(a[317:340, cx-37:cx-12], (110, 0, 230), (220, 145, 255))
        if cv2.countNonZero(pink) >= 65:
            result[stage(r, a, (cx-70, 348, 140, 32))] = cx
    return result


def open_stage(r, a, x, n):
    label = (x-70, 348, 140, 32)
    if stage(r, a, label) != n:
        raise Stop("EX 地图关卡不符")
    r.nav(BOARD, (x, 281), DECK, extra=(label, (x-40, 317, 80, 22)), timeout=50)
    time.sleep(.8)
    values, _ = verify(r, DECK, lambda a: (stage(r, a, NAME), tickets(r, a)))
    if values[0] != n:
        raise Stop("EX 选中关卡不符")
    return values[1]


def back(r):
    r.nav(DECK, (59, 666), BOARD)
    time.sleep(2)


TIPS = "defeat_tips defeat_close"
DEFEAT = "ex_defeat ex_list"
LOST_NAME = (556, 312, 170, 36)


def finish_defeat(r, rule, a):
    p = r.progress
    info = p.data["observations"][p.effect]
    if (p.pending["session"] != r.device.target.created
            or p.effect != f"season_ex_{info['lane']}_{info['stage']}"):
        raise Stop("EX 败北记录与当前出击不符")
    if rule == TIPS:
        r.send(TIPS, a, (639, 671), animated=True)
        rule, a = r.wait(DEFEAT, settle=.6)
    if rule != DEFEAT or stage(r, a, LOST_NAME) != info["stage"]:
        raise Stop("无法确认 EX 败北关卡")
    r.send(DEFEAT, a, (781, 534), extra=(LOST_NAME,))
    _, a = r.wait(BOARD, settle=2)
    xy = next_stage(a)
    if not xy:
        raise Stop("败北后未找到原 EX 关卡")
    now = open_stage(r, a, xy[0], info["stage"])
    if now not in (info["before"], info["before"]-1):
        raise Stop("EX 败北后票数与出击记录不符")
    r.ack(dict(result="defeat", after=now))
    back(r)


def advance(r, lane):
    _, a = r.wait(BOARD)
    xy = next_stage(a)
    if not xy:
        return
    n = stage(r, a, (xy[0]-70, 348, 140, 32))
    balance = open_stage(r, a, xy[0], n)
    blocked = None
    p = r.progress
    observed = p.data["observations"]
    while True:
        if r.progress.pending:
            reconcile(r, lane, n, balance)
        if observed.get("ex_trial") == lane and n > 1:
            blocked = observed[f"ex_limit_{lane}"]
            break
        if not balance:
            break
        values, a = verify(r, DECK, lambda a: inspect(r, a))
        selected, before, power, team = values
        if (selected, before) != (n, balance) or min(power, team) <= 0:
            raise Stop("EX 首通关卡或活动票数发生变化")
        prior = p.data.get("verified", {}).get(f"season_ex_{lane}_{n}", {})
        if prior.get("result") == "defeat":
            blocked = dict(stage=n, team=team, power=power, result="defeat")
            break
        # Preserve the active deck. Allow a small shortfall for first clears.
        if team*100 < power*95:
            blocked = dict(stage=n, team=team, power=power, tickets=balance)
            p.record(f"ex_limit_{lane}", blocked)
            if n != 1 or getattr(r.device, "try_first_ex", False) is not True or "ex_trial" in observed:
                break
            p.record("ex_trial", lane)
            log("ex_trial", lane=lane, **blocked)
        launch(r, lane, values, a)
        rule, result = r.wait(RESULT, FINAL, TIPS, DEFEAT, timeout=360, settle=1)
        if rule in (TIPS, DEFEAT):
            finish_defeat(r, rule, result)
            return blocked or dict(stage=n, team=team, power=power, result="defeat")
        r.send(rule, result, (1054, 627) if rule == RESULT else (945, 628))
        rule, a = r.wait(DECK, BOARD, timeout=50)
        time.sleep(1)
        if rule == BOARD:
            _, a = r.wait(BOARD)
            # No following deck at the last stage. Reopen the cleared stage
            # to verify its ticket balance before any sweep.
            x = cleared(r, a).get(n)
            if not x:
                raise Stop("EX 末关成绩待确认")
            now = open_stage(r, a, x, n)
            reconcile(r, lane, n+1, now)
            break
        n += 1
        (actual, balance), _ = verify(r, DECK, lambda a: (stage(r, a, NAME), tickets(r, a)))
        if actual != n:
            raise Stop("EX 结算后关卡未推进，不重复挑战")
    back(r)
    return blocked


def battles(r):
    p = r.progress
    candidates = []
    limits = []
    info = {}
    lanes = [0, 1]
    if p.pending:
        info = p.data["observations"][p.effect]
        lanes.sort(key=lambda lane: lane != info["lane"])
    for lane in lanes:
        if not open_board(r, lane):
            if p.pending:
                raise Stop("待核实的 EX 战斗入口未开放")
            continue
        if not (p.pending and "cost" in info):
            limits.append(advance(r, lane))
        _, a = r.wait(BOARD)
        done = cleared(r, a)
        if p.pending:
            if not ("cost" in info and info["stage"] in done):
                raise Stop("未找到待核实的 EX 关卡")
            open_stage(r, a, done[info["stage"]], info["stage"])
            check_skip(r, lane)
            back(r)
        if done:
            candidates.append((max(done), lane))
        back_to_hub(r, BOARD, (58, 650))
    if not candidates:
        # An unreadable map is not evidence of an underpowered first deck.
        if limits and all(limit and limit["stage"] == 1 for limit in limits):
            p.record("ex_blocked", limits)
            log("skipped", task="ex", reason="首关未取得可验证 S 级，保留剩余活动票", limits=limits)
            return
        raise Stop("未找到可核实的 S 级 EX 关卡")
    n, lane = max(candidates)
    sweep_stage(r, lane, n)


def bonus(r):
    if r.progress.data["observations"].get("ex_blocked"):
        return
    target = r.progress.data["observations"]["ex_end"]
    sweep_stage(r, target["lane"], target["stage"])


def sweep_stage(r, lane, n):
    if not open_board(r, lane):
        raise Stop("EX 入口状态改变")
    _, a = r.wait(BOARD)
    x = cleared(r, a).get(n)
    if not x:
        raise Stop("EX 扫荡关卡已变化")
    balance = open_stage(r, a, x, n)
    if r.progress.pending:
        balance = check_skip(r, lane)
    sweep(r, lane, n, balance)
    back(r)
    back_to_hub(r, BOARD, (58, 650))
