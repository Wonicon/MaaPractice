"""Claim the daily stone only after independent list, checkout and receipt checks."""
from functools import lru_cache
import re
import time

import cv2

from tech_runtime import ROOT, Stop, log

HOME = "home shop_btn"
STORE = "store house"
STORE_ENTRY = STORE + " goods_btn"
GOODS = "goods goods_x"
DAILY = GOODS + " fs_daily"
NAME = "デイリー無料ミラクルストーン"
TAB = (87, 311, 116, 37)
TITLE = (589, 55, 104, 36)
ITEM = (490, 109, 305, 34)
BUY = (745, 609, 59, 26)
ZERO = (803, 636, 23, 19)
ZERO_PADDED = (803, 635, 24, 24)
EFFECT = "free_stone"


@lru_cache(None)
def _template(name):
    path = ROOT / "resource_tech/image" / (name + ".png")
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def _score(image, template):
    return cv2.minMaxLoc(cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED))[1]


def card(image):
    """Search only fully visible slots. Read the text relative to this card."""
    region = image[147:595, 274:1228]
    template = _template("shop_goods_freeStone")
    matches = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(matches)
    if score < .65:
        return None
    return x + 274, y + 147


def match(name, image):
    if name == "fs_daily":
        b, g, r = cv2.mean(image[314:342, 61:81])[:3]
        return r > 230 and g < 90 and b > 120
    if name == "fs_confirm":
        return _score(image[36:103, 938:1004], _template("tech_tickets_close")) > .85
    if name == "fs_zero":
        # Recheck the entire DMM price in the final frame. The OCR crop alone
        # could accept the last digit of 500. The prefix must be empty white.
        button = image[607:660, 659:844]
        ref = _template("shop_goods_freeStone_buy")
        return (_score(button, ref) > .91
                and _score(button[31:48, 142:166], ref[31:48, 142:166]) > .86
                and cv2.cvtColor(button[32:48, 96:151], cv2.COLOR_BGR2GRAY).min() > 200)
    if name == "fs_receipt":
        tick = _template("tech_quest_reinforce_ok")[6:38, 2:40]
        return _score(image[545:620, 533:612], tick) > .9
    raise KeyError(name)


def _verify(r, image, expected):
    for roi, text in expected:
        value = r.read(image, roi, line=True)
        if roi == ZERO and not value:
            value = r.read(image, ZERO_PADDED, line=True)
        if value != text:
            raise Stop(f"免费石头未核实「{text}」，已停止")


def _buy(r, rule, image, position):
    x, y = position
    labels = [((x+2, y+175, 231, 29), NAME), ((x+91, y+209, 57, 34), "無料"),
              ((x+91, y+251, 55, 33), "購入"), ((x+98, y+279, 82, 25), "1/1")]
    _verify(r, image, labels)
    r.send(rule, image, (x+118, y+267), extra=[roi for roi, _ in labels])

    # The close icon appears before the popup settles at its final size.
    r.wait("fs_confirm")
    time.sleep(.35)
    _, dialog = r.wait("fs_confirm")
    if not match("fs_zero", dialog):
        raise Stop("未核实 DMM 价格为 0，未购买")
    _verify(r, dialog, [(TITLE, "購入確認"), (ITEM, NAME), (BUY, "購入"), (ZERO, "0")])
    r.send("fs_confirm fs_zero", dialog, (752, 632),
           extra=[TITLE, ITEM, BUY, ZERO_PADDED], effect=EFFECT)

    r.wait("fs_receipt", timeout=60)
    time.sleep(.35)
    _, receipt = r.wait("fs_receipt")
    confirm_receipt(r, receipt)


def _balance(r, receipt, roi):
    value = r.read(receipt, roi, line=True)
    if not value:
        # Small balances leave a wide blank margin in the fixed-width field.
        left, top, width, height = roi
        field = receipt[top:top+height, left:left+width]
        x, y, w, h = cv2.boundingRect(cv2.inRange(field, (0, 0, 0), (149, 149, 149)))
        if 12 <= h <= 27 and 3 <= w < width:
            value = r.read(receipt, (left+x-7, top+y-6, w+14, h+12), line=True)
    return value.replace(",", "")


def confirm_receipt(r, receipt):
    _verify(r, receipt, [((587, 114, 105, 32), "購入完了"), ((475, 209, 57, 36), "無償")])
    values = [_balance(r, receipt, roi)
              for roi in ((596, 211, 106, 36), (735, 210, 109, 36))]
    if (not all(re.fullmatch(r"[0-9]{1,8}", value) for value in values)
            or int(values[1]) - int(values[0]) != 10):
        raise Stop("免费石头到账数量未核实，保留待核实记录")
    r.ack("received 10 free stones")
    r.nav("fs_receipt", (636, 582), GOODS)


def stone(r):
    progress = r.progress
    if progress.done(EFFECT):
        return
    if progress.pending:
        if (progress.effect != EFFECT
                or progress.pending["session"] == r.device.target.created):
            raise Stop("免费石头提交待核实，需要重新登录")
        # Availability can change across a reconnect or a day boundary.
        # Never infer a purchase from an absent card or send another purchase.
        r.ack("unconfirmed after reconnect")
        progress.record(EFFECT, "unconfirmed; no second purchase")
        return
    r.nav(HOME, (1095, 667), STORE_ENTRY, timeout=35)
    r.nav(STORE_ENTRY, (292, 466), GOODS)
    for rule in (GOODS, DAILY):
        time.sleep(.55)
        _, image = r.wait(rule)
        pos = card(image)
        if pos:
            _buy(r, rule, image, pos)
            break
        if (rule == GOODS and not match("fs_daily", image)
                and r.read(image, TAB, line=True) == "デイリー"):
            r.send(rule, image, (145, 328), extra=[TAB])
            r.wait(DAILY)
            continue
        progress.record(EFFECT, "skipped: no visible free stone")
        log("skipped", task="stone", reason="未见可核实的免费石头")
        break
    # 商品購入 changes once claimed. Returning only needs the shop and Home.
    r.nav(GOODS, (1222, 103), STORE)
    r.nav(STORE, (172, 665), "home", timeout=35)
