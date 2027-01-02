"""Manual character episodes. Only play rows with an unclaimed gem reward."""
import time

import cv2
import numpy as np

from tech_runtime import ANCHORS, Stop, fingerprint, log

LIST = "ep_list ep_x"
DETAIL = "ep_love ep_open"
PLAY = "ep_play ep_ok ep_stone"
STORY = "ep_skip ep_auto"
SKIP = "ep_confirm ep_yes"
RECEIPT = "ep_receipt ep_got ep_done"


def reward(a, y):
    # Hover scales a row around its center, shifting the gem six pixels.
    for left in (804, 810, 809):
        bits, color = fingerprint(a, (left, y-30, 61, 60))
        for key in ("fresh", "paid"):
            _, pattern, mean = ANCHORS["ep_"+key]
            if (max(abs(x-z) for x, z in zip(color, mean)) <= 12
                    and (int(bits, 16) ^ int(pattern, 16)).bit_count() <= 16):
                return key
    if min(color) > 230 or max(color)-min(color) < 4:
        return "none"
    raise Stop(f"未知剧情奖励 y={y} {color}")


def read_all(r):
    count = 0
    while True:
        _, a = r.wait(LIST, settle=.5)
        rows = {y: reward(a, y) for y in range(209, 574, 91)}
        y = next((y for y, state in rows.items() if state == "fresh"), None)
        if y is None:
            log("episode_checked", rows=rows)
            return count
        r.send(LIST, a, (603, y), animated=True)
        _, b = r.wait(PLAY)
        r.send(PLAY, b, (746, 528))
        _, b = r.wait(STORY, timeout=90, settle=.4)
        r.send(STORY, b, (1089, 48))
        _, b = r.wait(SKIP)
        r.send(SKIP, b, (758, 565))
        _, b = r.wait(RECEIPT, timeout=90)
        r.send(RECEIPT, b, (641, 527))
        _, b = r.wait(LIST, settle=.5)
        if reward(b, y) != "paid":
            raise Stop("剧情奖励未变为獲得済")
        count += 1
        log("episode_received", y=y, stones=30)


def tap(r, mouse, rule, ref, xy, client_xy, extra, animated):
    """Let Unity acquire focus off the controls before a short tap."""
    import win32api
    from legacy import busy, over_window
    from tech_runtime import Interrupted, check_cancel, check_job, gui, stable
    d = r.device
    edge = gui.ClientToScreen(d.h, d.client_point((8, 195)))
    if not over_window(d.h, edge):
        raise Interrupted("窗口边缘被遮挡")
    win32api.SetCursorPos(edge)
    try:
        stamp = win32api.GetLastInputInfo()
        time.sleep(.32)
        check_cancel()
        b = d.capture()
        x, y = xy
        if (gui.GetCursorPos() != edge or busy() or stamp != win32api.GetLastInputInfo()
                or gui.ClientToScreen(d.h, client_xy) != mouse.point
                or not over_window(d.h, mouse.point) or r.overlay(b)
                or rule == LIST and x == 603 and reward(b, y) != "fresh"
                or not r.has(b, rule) or any(not stable(ref, b, box) for box in extra)
                or not animated and not stable(ref, b, (x-22, y-10, 44, 20))):
            raise Interrupted("停稳后界面或输入已变化")
        win32api.SetCursorPos(mouse.point)
        time.sleep(.045)
        check_cancel()
        if gui.GetCursorPos() != mouse.point or busy() or not over_window(d.h, mouse.point):
            raise Interrupted("点击前鼠标被占用")
        check_job(d.ctrl.post_click(*client_xy))
    finally:
        if gui.GetCursorPos() == edge and not busy():
            win32api.SetCursorPos(mouse.position)


TITLE = (716, 92, 285, 32)
NAME = (716, 125, 409, 58)


def level(r, a):
    values = [r.read(a, roi, line=True, threshold=.65) for roi in
              ((1172, 82, 35, 35), (1176, 84, 28, 32), (1169, 78, 42, 44))]
    for value in values:
        if value.isdecimal() and len(value) <= 3 and values.count(value) >= 2:
            return int(value)
    raise Stop(f"好感不明 {values}")


def identity(r, a):
    return tuple(r.read(a, rect, line=True, threshold=.55) for rect in (TITLE, NAME))


def letters(a):
    # The animated character behind the title defeats whole-region comparison.
    patch = a[93:182, 716:1120]
    v = patch.min(axis=2)
    outline = (np.ptp(patch, axis=2) < 10) & (v > 65) & (v < 139)
    white = cv2.dilate((v > 228).astype("uint8"), np.ones((9, 9), "uint8"))
    return outline.astype("uint8") & white


def similarity(a, b):
    return cv2.matchTemplate(letters(a), letters(b), cv2.TM_CCOEFF_NORMED)[0, 0]


def following(r, a):
    r.send(DETAIL, a, (1247, 355), animated=True)
    deadline = time.monotonic()+50
    while time.monotonic() < deadline:
        time.sleep(.4)
        _, b = r.wait(DETAIL, timeout=60, settle=.6)
        if similarity(a, b) < .65:
            time.sleep(.45)
            _, c = r.wait(DETAIL)
            if similarity(b, c) > .72 and similarity(a, c) < .65:
                return c
    raise Stop("尚未确认切换角色")


def walk(r, group, previous=()):
    seen = list(previous)
    _, a = r.wait(DETAIL, settle=.8)
    first = None if previous else a
    for _ in range(400):
        key = identity(r, a)
        love = level(r, a)
        log("episode_character", group=group, index=len(seen)+1, key=key, level=love)
        if not any(key):
            raise Stop("无法识别角色")
        if first is not None and len(seen) > 1 and similarity(first, a) > .75:
            return len(seen)
        if key in seen:
            if first is not None or key != seen[0] or len(seen) < 2:
                raise Stop("检测到重复角色，请核实列表")
            return len(seen)
        if love < 7:
            raise_love(r, a, love)
        r.nav(DETAIL, (480, 650), LIST, timeout=10)
        count = read_all(r)
        seen.append(key)
        r.progress.record(group+str(len(seen)), dict(key=key, count=count, level=love))
        r.nav(LIST, (882, 108), DETAIL)
        _, a = r.wait(DETAIL, settle=.45)
        a = following(r, a)
    raise Stop("角色遍历超限")

GIFTS = "ep_present ep_recommend"
PREVIEW = (396, 343, 39, 39)


def preview(r, a):
    values = [r.read(a, rect, line=True, threshold=.7)
              for rect in (PREVIEW, (401, 345, 30, 35), (399, 342, 35, 42))]
    for v in values:
        if v in "1234567" and len(v) == 1 and values.count(v) >= 2:
            return int(v)
    raise Stop(f"礼物预览不明 {values}")


def select(r, current):
    for value in range(current, 7):
        _, a = r.wait(GIFTS, settle=.35)
        if preview(r, a) != value:
            raise Stop("好感预览与预期不一致")
        r.send(GIFTS, a, (745, 511), extra=(PREVIEW,))
    _, a = r.wait(GIFTS+" ep_send", settle=.55)
    if preview(r, a) != 7:
        raise Stop("好感预览未确认到 7")
    return a


def raise_love(r, a, current):
    r.send(DETAIL, a, (1191, 99), extra=((1167, 81, 45, 38),))
    _, b = r.wait(GIFTS+" ep_empty", settle=.5)
    if preview(r, b) != current:
        raise Stop("当前好感与角色页不符")
    b = select(r, current)
    rule = GIFTS+" ep_send ep_gift7"
    if not r.has(b, rule):
        raise Stop("未检测到好感目标 7")
    # Never retry the actual submission. Re-entering the character reads its
    # server level again before selecting any gifts.
    r.send(rule, b, (746, 619), extra=(PREVIEW, (310, 345, 32, 36), (480, 150, 540, 320)))
    up = "ep_up ep_to7"
    _, b = r.wait(up, timeout=60, settle=.4)
    r.send(up, b, (641, 348))
    ready = GIFTS+" ep_empty ep_current7 ep_gift_x"
    unlocked = "ep_unlocked ep_unlock_x ep_ok"
    page, b = r.wait(unlocked, ready, settle=.55)
    if page == unlocked:
        r.send(page, b, (746, 528))
        _, b = r.wait(ready, settle=.5)
    r.send(ready, b, (1030, 79))
    _, b = r.wait(DETAIL, settle=.6)
    if level(r, b) != 7 or similarity(a, b) < .65:
        raise Stop("送礼后角色或好感异常")
    log("episode_love", before=current, after=7)


def run(r):
    r.nav("ep_menu home", (547, 661), "ep_team", animated=True)
    for group, x in (("battle", 723), ("assist", 866)):
        _, a = r.wait("ep_team", settle=1)
        page = "ep_team ep_"+group
        if not r.has(a, page):
            r.nav("ep_team", (x, 39), page)
        _, a = r.wait(page, settle=1)
        r.send(page, a, (86, 197), animated=True)
        n = walk(r, group)
        log("episode_completed", group=group, characters=n)
        r.nav(DETAIL+" ep_back", (59, 646), "ep_team")
    r.nav("ep_team ep_teamhome", (169, 666), "home")
