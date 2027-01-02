"""Season Event discovery and shared story flow. Independent of daily quests and ordinary raid tickets."""
from functools import lru_cache
from contextvars import ContextVar
import json
from pathlib import Path
import re
import time

import cv2
import numpy as np

from tech_runtime import ASSETS, Interrupted, Stop, WaitExpired, log, stable
from vision import crop

UI = json.loads(Path(__file__).with_name("season_ui.json").read_text("utf8"))
QUEST = "quest_back ev_event"
LIST = "quest_back ev_tab ev_schedule"
HUB = "ev_season ev_mission ev_exchange ev_book"
MAP = "ev_story_back ev_story_home ev_story_map"
PLAY = "ev_playback ev_play_ok"
PARTY = "ev_party ev_fixed ev_sortie"
SCENE = "ev_scene ev_auto"
SKIP = "ev_skip ev_skip_ok"
UNLOCK = "ev_unlock ev_padlock"
REWARD = "ev_loot ev_ok"
RESULT = "ev_result ev_onward"
FINAL = "ev_result ev_final"
_text = ContextVar("season_text", default=None)


@lru_cache(None)
def template(key):
    path = ASSETS / "season" / (key+".png")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def locate(a, key, box=None):
    x, y, w, h = box or UI[key]
    ref = template(key)
    scores = cv2.matchTemplate(a[y:y+h, x:x+w], ref, cv2.TM_CCOEFF_NORMED)
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
    return score, (x+dx+ref.shape[1]//2, y+dy+ref.shape[0]//2)


def schedule_slots(a):
    """Find complete purple schedule strips, excluding orange reward-only entries."""
    mask = cv2.inRange(a[115:600, 600:1224], (205, 50, 60), (255, 166, 224))
    slots = [(int(y)+115, int(x)+600)
             for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]
             if 260 <= w <= 290 and 21 <= h <= 29 and area > 3500]
    return sorted(slots)


def currency(a, key):
    scores = [(locate(a, key+suffix, UI[key])[0], suffix)
              for suffix in ("", "_red", "_pink")]
    score, suffix = max(scores)
    return suffix if score >= .86 else None


def match(a, key):
    if key in ("wallet", "cash"):
        return currency(a, key) is not None
    if key == "ex_pass":
        return (max(locate(a, k)[0] for k in ("ex_pass", "ex_ticket")) >= .86
                or locate(a, "ex_pass_pink", UI["ex_pass"])[0] >= .90)
    if key == "schedule":
        return bool(schedule_slots(a))
    if key in ("challenge", "ticket", "minus", "plus"):
        return max(locate(a, k)[0] for k in (key, key+"_alt")) >= .86
    if key == "raid":
        return locate(a, key)[0] >= .75
    if key == "hint":
        guard = _text.get()
        return guard is not None and stable(guard[0], a, guard[1])
    if key == "story_map":
        return max(locate(a, k)[0] for k in ("map", "map2")) > .66
    return locate(a, key)[0] >= .86


def hint_box(a, lines):
    """Restrict tutorial taps to the white navigation text itself on dark gray."""
    if any(re.search(r"購入|有償|回復|消費|キャンセル|決定|交換確認|出撃|DMM|しますか", text)
           for text, _, _ in lines):
        return None
    for text, box, score in lines:
        if score < .85 or not re.search(r"タップし|タップで|クリックし|チュートリアル|TAPTO(NEXT|CONTINUE)",
                                        text.upper().replace(" ", "")):
            continue
        x, y, w, h = box
        if not (105 <= w <= 1120 and 12 <= h <= 58 and x > 10 and y > 75):
            continue
        pixels = crop(a, box)
        if (np.mean(pixels.max(axis=2) < 110) > .48 and
                np.mean(pixels.min(axis=2) > 204) > .055):
            return box


def tutorial(r, a):
    from bonus import _lines
    if r.progress.pending or match(a, "scene") or match(a, "result"):
        return
    box = hint_box(a, _lines(r, a))
    if box:
        x, y, w, h = box
        token = _text.set((a, box))
        try:
            r.send("ev_hint", a, (x+w//2, y+h//2), extra=(box,))
        finally:
            _text.reset(token)


def enter(r):
    r.nav("home quest_btn", (724, 669), QUEST, timeout=50)
    r.nav(QUEST, (1164, 657), LIST)
    select_event(r)


def banner_signature(a, banner):
    # A compact visual identity independent of slot and notification badge.
    logo = crop(a, banner)[12:92, 10:260]
    thumb = cv2.resize(logo, (12, 4), interpolation=cv2.INTER_AREA)
    return thumb.tobytes().hex()


def same_banner(current, saved):
    if saved is None:
        return True
    lhs = np.frombuffer(bytes.fromhex(current), np.uint8)
    rhs = np.frombuffer(bytes.fromhex(saved), np.uint8)
    return lhs.shape == rhs.shape and cv2.absdiff(lhs, rhs).mean() < 8


def season_card(r, a):
    observed = r.progress.data.get("observations", {})
    old = observed.get("period")
    candidates = []
    for y, x in schedule_slots(a):
        banner = (x, y-107, 277, 103)
        if (y < 220 or locate(a, "first", (x-3, y-3, 72, 32))[0] < .86
                or locate(a, "attraction", banner)[0] >= .83
                or locate(a, "stamp_banner", banner)[0] >= .83):
            continue
        date_box = (x+76, y-1, 175, 24)
        date = r.read(a, date_box, line=True)
        if not re.fullmatch(r"\d{4}/\d\d/\d\d\d\d:\d\d", date):
            raise Stop("活动截止时间无法确认")
        if ((not old or old == date)
                and same_banner(banner_signature(a, banner), observed.get("banner"))):
            candidates.append((date, (x+141, y-52), banner, date_box))
    if len(candidates) != 1:
        raise Stop("无法唯一确定开放中的季节活动，或活动已换期")
    return candidates[0]


def select_event(r):
    time.sleep(.8)
    (date, xy, banner, date_box), a = verify(r, LIST, lambda a: season_card(r, a))
    signature = banner_signature(a, banner)
    r.send(LIST, a, xy, extra=(date_box, banner))
    _, a = r.wait(HUB, timeout=50)
    if (r.read(a, (8, 77, 147, 25), line=True) != "シーズンイベント"
            or r.read(a, (117, 562, 184, 27), line=True) != date):
        raise Stop("季节活动标题或截止时间不符")
    r.progress.record("period", date)
    if "banner" not in r.progress.data["observations"]:
        r.progress.record("banner", signature)


def back_to_hub(r, source, xy):
    rule, _ = r.nav(source, xy, HUB, LIST, timeout=50)
    if rule == LIST:
        select_event(r)


def next_stage(a):
    score, (x, _) = locate(a, "next")
    if score < .85:
        return None
    if not 60 <= x <= 1220:
        raise Stop("NEXT 未完整显示")
    box = (x-41, 246, 82, 77)
    if locate(a, "locked", box)[0] >= .86:
        return None
    if max(locate(a, k, box)[0] for k in ("novel", "sword", "boss")) < .84:
        raise Stop("无法确认 NEXT 下的故事或战斗图标")
    return x, 281


def story(r):
    r.nav(HUB, (874, 518), MAP, timeout=50)
    advance(r)


def finish_story(r, a):
    from bonus import _lines
    labels = [text.replace(" ", "") for text, box, score in _lines(r, a)
              if score >= .8 and 100 <= box[1] < 235]
    scheduled = next((m[0] for v in labels
                      if (m := re.search(r"(?:\d{4}年)?\d+月\d+日", v))), None)
    if "NEXT" in labels or (match(a, "locked") and not scheduled):
        raise Stop("仍有 NEXT 或锁定原因不明，保留故事地图")
    back_to_hub(r, MAP, (60, 649))
    r.progress.record("story", dict(next_date=scheduled, complete=not scheduled))


def advance(r):
    """Both a novel and a fixed battle can chain into the next episode."""
    clicks = {PLAY: (748, 528), PARTY: (1181, 623), SCENE: (1089, 49),
              SKIP: (749, 562), RESULT: (945, 628), UNLOCK: (640, 636),
              REWARD: (639, 525), FINAL: (945, 628)}
    prev = None
    seen = set()
    for _ in range(240):
        eligible = [k for k in (MAP, *clicks) if k != prev]
        if prev == MAP:
            try:
                rule, a = r.wait(*eligible, timeout=10)
            except WaitExpired:
                # A map click can be ignored during the camera animation.
                # Retry once only if the same NEXT marker and label remain.
                frame = r.device.capture()
                if (not r.overlay(frame) and r.has(frame, MAP+" ev_next")
                        and next_stage(frame) == xy and stable(a, frame, label)
                        and r.read(frame, label, line=True).replace("リ-", "リー") == episode):
                    r.send(MAP+" ev_next", frame, xy, extra=(label, (x-29, 255, 58, 57)))
                rule, a = r.wait(*eligible, timeout=70)
        else:
            rule, a = r.wait(*eligible, timeout=360 if prev in (SKIP, PARTY) else 70)
        if rule == MAP:
            time.sleep(1.6)
            _, a = r.wait(MAP)
            xy = next_stage(a)
            if not xy:
                # NEXT can be late as the camera scrolls.
                time.sleep(1.5)
                _, a = r.wait(MAP)
                xy = next_stage(a)
            if not xy:
                return finish_story(r, a)
            x = xy[0]
            label = (x-70, 348, 140, 32)
            episode = r.read(a, label, line=True).replace("リ-", "リー")
            if not re.fullmatch(r"ストーリー[0-9]{1,2}話", episode):
                raise Stop("无法识别 NEXT 所指的故事话数")
            if episode in seen:
                raise Stop("故事未推进，停止重复关卡")
            seen.add(episode)
            r.send(MAP+" ev_next", a, xy, extra=(label, (x-29, 255, 58, 57)))
        else:
            if rule == REWARD:
                # An unlock overlay may arrive just after the loot panel.
                time.sleep(1.2)
                rule, a = r.wait(UNLOCK, REWARD)
            if rule == PARTY:
                time.sleep(1)
                _, a = r.wait(PARTY)
                if r.read(a, (85, 38, 137, 32), line=True) != "固定パーティ":
                    raise Stop("无法核实固定队伍")
            try:
                r.send(rule, a, clicks[rule], animated=rule == UNLOCK)
            except Interrupted:
                # Edge may present FUNCTION UNLOCK during the pointer warning.
                if rule != REWARD:
                    raise
                rule, a = r.wait(UNLOCK, timeout=3)
                r.send(rule, a, clicks[rule], animated=True)
        prev = rule
        time.sleep(.8)
    raise Stop("剧情步骤超限")


def number(r, a, rect):
    value = r.read(a, rect, line=True)
    if not re.fullmatch(r"0|[1-9][0-9]{0,6}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2}", value):
        raise Stop(f"活动数量无法核实 {value!r}")
    return int(value.replace(",", ""))


def verify(r, rule, read):
    """Require two matching reads before choosing an amount or spending."""
    _, a = r.wait(rule)
    first = read(a)
    time.sleep(.35)
    _, a = r.wait(rule)
    second = read(a)
    if first != second:
        raise Stop("活动页面数值变化，取消操作")
    return second, a


def battle_step(r):
    import season_ex
    import season_raid
    _, a = r.wait(HUB)
    if r.has(a, season_raid.ENTRY):
        mode, action = "raid", season_raid.raid
    elif r.has(a, season_ex.ENTRY):
        mode, action = "ex", season_ex.battles
    else:
        raise Stop("无法判断季节活动的战斗类型")
    p = r.progress
    observed = p.data["observations"]
    if observed.get("battle", mode) != mode or (mode == "ex" and observed.get("finished_raid")):
        raise Stop("季节活动的战斗类型已改变")
    p.record("battle", mode)
    return mode, action


def steps(r):
    from season_rewards import missions, exchange
    yield "story", story
    mode, action = battle_step(r)
    yield mode, action
    yield "missions", missions
    if mode == "ex":
        from season_ex import bonus
        yield "ex_bonus", bonus
    yield "exchange", exchange


def run(r):
    p = r.progress
    if p.queue[:1] != ["event"]:
        raise Stop("季节活动需要单独启动")
    r.wait_interrupt = tutorial
    try:
        enter(r)
        for name, action in steps(r):
            step = "finished_"+name
            if p.data["observations"].get(step):
                continue
            if p.pending and not p.effect.startswith("season_"+name+"_"):
                raise Stop("上次操作与当前活动步骤不符")
            log("season_step", step=name)
            action(r)
            if p.pending:
                raise Stop("活动操作仍待核实")
            r.wait(HUB)
            p.record(step, True)
        r.nav(HUB+" ev_story_home", (139, 648), "home", timeout=50)
    finally:
        r.wait_interrupt = None
