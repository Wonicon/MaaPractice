"""The second Season Event. Independent of daily quests and ordinary raid tickets."""
from functools import lru_cache
from contextvars import ContextVar
import json
from pathlib import Path
import re
import time

import cv2
import numpy as np

from tech_runtime import ASSETS, Stop, WaitExpired, log, stable
from vision import crop

UI = json.loads(Path(__file__).with_name("season_ui.json").read_text("utf8"))
QUEST = "quest_back ev_event"
LIST = "quest_back ev_tab ev_first ev_period"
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


def match(a, key):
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


def select_event(r):
    time.sleep(.6)
    _, a = r.wait(LIST)
    # The first two date strips identify the two columns. Only the upper
    # right banner is allowed. Require the actual season label after entry.
    # Stop before the trailing まで label, which OCR can read as a lone ま.
    date_box = (1002, 238, 175, 24)
    date = r.read(a, date_box, line=True)
    old = r.progress.data.get("observations", {}).get("period")
    if not re.fullmatch(r"\d{4}/\d\d/\d\d\d\d:\d\d", date) or (old and old != date):
        raise Stop("第二格活动的截止时间无法确认或已变更")
    r.send(LIST, a, (1068, 187), extra=(date_box, (941, 142, 240, 84)))
    _, a = r.wait(HUB, timeout=50)
    if r.read(a, (8, 77, 147, 25), line=True) != "シーズンイベント":
        raise Stop("第二格不是可识别的季节活动")
    r.progress.record("period", date)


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
    scheduled = next((v for v in labels if re.search(r"\d+月\d+日", v)), None)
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
            if rule == PARTY:
                if r.read(a, (85, 38, 137, 32), line=True) != "固定パーティ":
                    raise Stop("无法核实固定队伍")
            r.send(rule, a, clicks[rule], animated=rule == UNLOCK)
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


def run(r):
    import season_raid
    from season_rewards import missions, exchange
    p = r.progress
    if p.queue[:1] != ["event"]:
        raise Stop("季节活动需要单独启动")
    r.wait_interrupt = tutorial
    try:
        enter(r)
        for name, action in (("story", story), ("raid", season_raid.raid),
                             ("missions", missions), ("exchange", exchange)):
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
