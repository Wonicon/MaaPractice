"""Stamp Rally. Only spend the red stamp material in a verified bulk dialog."""
import re
import time

import cv2

from season import QUEST, REWARD, locate, tutorial, verify
from tech_runtime import Stop

LIST = "quest_back ev_tab"
BOARD = "ev_stamp_title ev_stamp_corner ev_stamp_back ev_stamp_home stamp_bright"
BULK = BOARD+" ev_stamp_matome"
CONFIRM = "ev_stamp_dialog ev_stamp_required ev_stamp_token ev_stamp_confirm"
PAGE = (607, 33, 65, 27)
EXPIRY = (525, 639, 231, 27)
BUTTON = (1071, 644, 157, 35)
MATERIALS = (346, 252, 587, 277)
MESSAGE = (353, 157, 567, 32)
DATE = re.compile(r"\d{4}/\d\d/\d\d\d\d:\d\d")


def last_banner(a):
    # The shop, seasonal event and stamp rally share the purple schedule strip.
    # Find the last occupied slot in reading order, then check the stamp logo.
    mask = cv2.inRange(a[115:600, 600:1224], (205, 50, 60), (255, 166, 224))
    slots = [(int(y)+115, int(x)+600)
             for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]
             if 260 <= w <= 290 and 21 <= h <= 29 and area > 3500]
    if not slots:
        raise Stop("活动列表未显示完整日期条")
    bottom = max(y for y, x in slots)
    y, x = max((v for v in slots if bottom-v[0] < 8), key=lambda v: v[1])
    logo = (x, y-107, 277, 103)
    if locate(a, "stamp_banner", logo)[0] < .83:
        return None
    return logo, (x+76, y-3, 170, 28)


def open_rally(r):
    r.nav("home quest_btn", (724, 669), QUEST, timeout=50)
    # The quest bar appears before the map finishes its initial transition.
    time.sleep(1.2)
    r.nav(QUEST, (1164, 657), LIST)
    time.sleep(1)
    card, a = verify(r, LIST, last_banner)
    p = r.progress
    if card is None:
        if p.pending:
            raise Stop("待核实的集章活动不在末格")
        p.record("stamp", "last event is not Stamp Rally")
        r.nav(LIST, (60, 650), "home", timeout=45)
        return None
    logo, date_box = card
    expiry = r.read(a, date_box, line=True)
    saved = p.data.get("observations", {}).get("expiry")
    if not DATE.fullmatch(expiry) or (saved and expiry != saved):
        raise Stop("集章活动已换期或截止时间无法识别")
    p.record("expiry", expiry)
    x, y, w, h = logo
    r.send(LIST+" ev_stamp_banner ev_stamp_date", a, (x+w//2, y+h//2), extra=(logo, date_box))
    r.wait(BOARD, timeout=60)
    return expiry


def read_page(r, a, expiry):
    value = r.read(a, PAGE, line=True)
    if not re.fullmatch(r"[1-9]\d?/[1-9]\d?", value):
        raise Stop("集章页码不清晰")
    current, total = map(int, value.split("/"))
    if current > total or r.read(a, EXPIRY, line=True) != expiry+"まで":
        raise Stop("集章页码或活动期限不符")
    if current > 1 and not r.has(a, "ev_stamp_left"):
        raise Stop("集章页码和翻页箭头不符")
    return current, total, r.has(a, BULK)


def material_count(r, a):
    # Only the first slot may contain an item. Reject other currencies or fees.
    if (a[258:520, 480:922].std() > 4 or a[379:520, 360:480].std() > 4
            or r.read(a, MESSAGE, line=True) != "以下のアイテムを消費して解放可能なスタンプを全て解放します。"
            or (r.read(a, (745, 570, 52, 36), line=True)
                or r.read(a, (748, 573, 48, 34), line=True)) != "OK"):
        raise Stop("未确认仅消耗集章道具")
    text = re.sub(r"^[×x]", "", r.read(a, (432, 337, 34, 25), line=True))
    if not text:
        text = (r.read(a, (444, 337, 22, 25), line=True)
                or r.read(a, (444, 334, 22, 28), line=True))
    if not re.fullmatch(r"[1-9]|1[0-3]", text):
        raise Stop("集章道具数量不符")
    return int(text)


def unlock(r, page, a):
    if r.read(a, BUTTON, line=True) != "まとめて解放":
        raise Stop("集章一键解放按钮不符")
    r.send(BULK, a, (1141, 663), extra=(PAGE, EXPIRY, BUTTON))
    r.wait(CONFIRM)
    time.sleep(.5)
    count, dialog = verify(r, CONFIRM, lambda b: material_count(r, b))
    key = f"stamp_{page}"
    r.progress.record(key, dict(page=page, count=count))
    r.send(CONFIRM, dialog, (755, 590), effect=key, extra=(MATERIALS, MESSAGE, PAGE))
    _, receipt = r.wait(REWARD, timeout=55)
    r.ack(dict(page=page, stamps=count, receipt=True))
    r.send(REWARD, receipt, (637, 526))


def pages(r, expiry):
    p = r.progress
    previous = total = None
    turned = False
    while True:
        r.wait(BOARD, timeout=55)
        # A full card advances automatically after the reward animation.
        time.sleep(1.1)
        state, a = verify(r, BOARD, lambda b: read_page(r, b, expiry))
        page, size, active = state
        if total is not None and (size != total or page not in (previous, previous+1)
                                  or turned and page == previous):
            raise Stop("集章翻页未确认，停止点击")
        previous, total = page, size
        if p.pending:
            saved = p.data["observations"][p.effect]["page"]
            if page > saved or (page == saved and not active):
                r.ack(dict(page=saved, receipt=False, status="no longer claimable"))
            elif page == saved:
                raise Stop("上次集章提交未核实，禁止重复解放")
            elif active:
                raise Stop("恢复集章时页码回退")
        if active:
            if p.done(f"stamp_{page}"):
                raise Stop("集章页已提交，未重复点击")
            unlock(r, page, a)
            turned = False
            continue
        if page == total:
            if p.pending:
                raise Stop("未找到待核实的集章页")
            p.record("last_page", page)
            r.nav(BOARD, (138, 661), "home", timeout=50)
            return
        # The right arrow bobs horizontally. Recheck the counter just before input.
        rule = BOARD+" ev_stamp_right"
        _, a = r.wait(rule)
        if read_page(r, a, expiry) != state:
            turned = False
            continue
        r.send(rule, a, (1234, 340), extra=(PAGE, EXPIRY), animated=True)
        turned = True


def run(r):
    if r.progress.queue[:1] != ["stamp"]:
        raise Stop("集章活动需要单独启动")
    r.wait_interrupt = tutorial
    try:
        expiry = open_rally(r)
        if expiry:
            pages(r, expiry)
    finally:
        r.wait_interrupt = None
