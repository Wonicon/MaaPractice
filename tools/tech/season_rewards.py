"""Season mission sidebar and event-only trades."""
from dataclasses import dataclass, replace
import re
import time
import unicodedata

import cv2

from season import UI, HUB, REWARD, currency, locate, match, number, verify
from tech_runtime import Stop

PANEL = "ev_missions ev_cross ev_bulk"
BULK = (985, 619, 103, 39)
SIDEBAR = (164, 93, 214, 460)


def badges(a):
    # A seventh tab may expose only its top edge and half a red badge.
    mask = cv2.inRange(a[90:554, 346:380], (105, 20, 227), (180, 95, 255))
    rows = set()
    for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if 11 <= w <= 32 and 6 <= h <= 23 and area >= 45:
            row = round((int(y)+90-94)/75)
            if 0 <= row <= 6 and abs(int(y)+90-(94+75*row)) <= 6:
                rows.add(row)
    return sorted(rows)


def claimable(a):
    return a[619:657, 961:1109, 0].mean() > 223


def selected_tab(a, row):
    # Dark text on white can lower the green mean. Require a pink background.
    y = min(549, 112+75*row)
    patch = a[y-2:y+3, 170:215]
    return ((patch[:, :, 2] > 220) & (patch[:, :, 1] < 165)).mean() > .45


def missions(r):
    r.nav(HUB, (552, 498), PANEL)
    p = r.progress
    for _ in range(12):
        time.sleep(.65)
        rows, a = verify(r, PANEL, badges)
        if p.pending:
            row = p.data["observations"][p.effect]["row"]
            if row in rows:
                raise Stop("上次活动任务领取仍有红点，需核实")
            r.ack("badge cleared after reconnect")
        if not rows:
            if claimable(a) or not match(a, "disabled"):
                raise Stop("未找到红点，但无法确认一键领取已变灰")
            r.nav(PANEL, (1098, 58), HUB)
            return
        selected = [i for i in rows if selected_tab(a, i)]
        row = selected[0] if selected else rows[0]
        if not selected:
            y = min(130+75*row, 551)
            r.send(PANEL, a, (246, y), extra=(SIDEBAR,))
            time.sleep(.65)
            _, a = r.wait(PANEL)
        if (row not in badges(a) or not claimable(a)
                or r.read(a, BULK, line=True) != "一括受取"):
            raise Stop("红点页一键领取未确认")
        key = f"season_missions_{len(p.data['verified'])}"
        p.record(key, dict(row=row))
        r.send(PANEL, a, (1034, 638), effect=key, extra=(BULK, SIDEBAR))
        _, receipt = r.wait(REWARD, timeout=45)
        r.ack("received")
        r.send(REWARD, receipt, (636, 525))
        r.wait(PANEL)
    raise Stop("活动任务红点未清空")


STORE = "ev_store ev_coins ev_close ev_wallet"


def scroll(r, delta):
    _, a = r.wait(STORE)
    r.scroll(STORE, a, (738, 354), delta)
    time.sleep(.9)
    return r.wait(STORE)[1]


@dataclass(frozen=True)
class Item:
    key: str
    name: str
    x: int
    offset: int  # centre of the item icon to the name baseline
    price: int
    limit: int


# Only these six items, in order. The fourth card in row one is a raid ticket.
ITEMS = (
    Item("pickup", "PICKUPガチャチケット", 396, 81, 1000, 10),
    Item("parfait", "ブレイクパフェセット", 628, 83, 300, 15),
    Item("float", "ブレイクフロートセット", 859, 81, 100, 15),
    Item("soda", "ブレイクソーダセット", 1091, 80, 70, 15),
    Item("red", "ドリームゼリー(赤)", 628, 78, 300, 20),
    Item("blue", "ドリームゼリー(青)", 859, 85, 300, 20),
)
CONFIRM = "ev_confirm ev_cash ev_accept ev_maximum"
BOUGHT = "ev_bought ev_bought_ok"
WALLET = (1090, 18, 149, 34)
NAME = (530, 313, 221, 33)
BEFORE = (555, 405, 122, 37)
AFTER = (705, 405, 119, 37)
COUNT = (613, 461, 54, 35)


def wallet(r, a):
    # Currency is right-aligned in the header.
    dark = (a[24:48, 1090:1230].max(axis=2) < 140).any(axis=0)
    if not dark.any():
        raise Stop("未识别到活动币")
    left = 1090+int(dark.argmax())-7
    return number(r, a, (left, 18, 1236-left, 34))


def normalized(text):
    text = unicodedata.normalize("NFKC", text).upper()
    return (text.replace("プレイク", "ブレイク").replace("バフェ", "パフェ")
            .replace("ガチヤ", "ガチャ"))


def find_icon(a, item):
    # Sold-out goods move to the end, shifting other cards across columns.
    score, (x, y) = locate(a, item.key, (285, 145, 925, 512))
    column = min((396, 628, 859, 1091), key=lambda cx: abs(x-cx))
    if score < .76 or abs(x-column) > 6:
        return None, None
    return column, y+item.offset


def position(a, item):
    column, y = find_icon(a, item)
    if column != item.x:
        return None
    return y


def find(r, item):
    for _ in range(9):
        _, a = r.wait(STORE)
        column, y = find_icon(a, item)
        if y is not None and 218 <= y <= 530:
            return column, y
        # Break sets are below the first row. Always return to the top for jelly.
        delta = -120 if item in ITEMS[1:4] else 120
        if y is not None:
            delta = -120 if y > 530 else 120
        scroll(r, delta)
    raise Stop("交换所未定位到 "+item.name)


def medal_matches(a, x, y):
    suffix = currency(a, "wallet")
    if suffix is None:
        return False
    if suffix:
        return locate(a, "medal"+suffix, (x-78, y+20, 46, 42))[0] >= .78
    score, (cx, cy) = locate(a, "medal", (x-78, y+20, 46, 42))
    if score >= .67:
        return True
    # Scrolling can shift the small medal by a fraction of a pixel.
    if score < .62 or abs(cx-(x-57)) > 2 or abs(cy-(y+40)) > 2:
        return False
    colour = cv2.mean(a[cy-12:cy+12, cx-12:cx+12])[:3]
    return all(abs(u-v) <= 8 for u, v in zip(colour, (167, 128, 116)))


def card(r, a, item, y):
    x = item.x
    if position(a, item) != y:
        raise Stop("商品位置变化")
    name = r.read(a, (x-96, y-15, 192, 31), line=True)
    if normalized(name) != item.name:
        raise Stop(f"商品名称不符 {item.name} / {name}")
    # A tight crop can drop the second digit of 15/15. Require agreement
    # across differently aligned crops before calculating a purchase.
    readings = [r.read(a, (x+dx, y+97, 75, 22), line=True) for dx in (-11, -9, -7, -5, -3)]
    value = next((v for v in readings if readings.count(v) >= 3), "")
    if not value:
        # A single remaining digit (e.g. 3/10) can be blank at height 22.
        # Keep the leading edge so 13/15 cannot be truncated to 3/15.
        taller = [r.read(a, (x+dx, y+97, 75, 24), line=True) for dx in (-9, -7, -5, -3)]
        if taller[0] and taller.count(taller[0]) >= 3 and all(v in ("", taller[0]) for v in readings):
            value = taller[0]
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", value)
    if not m or int(m[2]) != item.limit or int(m[1]) > item.limit:
        sold = normalized(r.read(a, (x-95, y+56, 190, 74)))
        if re.search(r"SOLDOUT|交換済み|売り切れ", sold):
            return 0, wallet(r, a)
        raise Stop("剩余限兑次数无法确认 "+value)
    left = int(m[1])
    if left and (number(r, a, (x-9, y+24, 98, 35)) != item.price
                 or not medal_matches(a, x, y)
                 or locate(a, "trade_button", (x-39, y+60, 80, 43))[0] < .86):
        raise Stop("活动币单价、图标或兑换按钮不符")
    return left, wallet(r, a)


def checkout(r, a, item, before, quantity):
    if normalized(r.read(a, NAME, line=True)) != item.name:
        raise Stop("兑换确认框的品名不符")
    amounts = tuple(number(r, a, box) for box in (BEFORE, AFTER, COUNT))
    if amounts != (before, before-item.price*quantity, quantity):
        raise Stop(f"兑换确认框的余额或数量不符 {amounts}")
    return amounts


def trade(r, item, y, a, left, before):
    coin = currency(a, "wallet")
    if coin is None:
        raise Stop("未确认活动币")
    qty = min(left, before//item.price)
    x = item.x
    r.send(STORE, a, (x, y+81), extra=(WALLET, (x-97, y-19, 194, 139)))
    r.wait(CONFIRM)
    time.sleep(.55)
    _, a = r.wait(CONFIRM)
    if coin != currency(a, "cash"):
        raise Stop("确认框与商品的活动币不符")
    checkout(r, a, item, before, 1)
    if qty > 1:
        if r.read(a, (813, 463, 49, 30), line=True) != "最大":
            raise Stop("无法核实最大兑换按钮")
        r.send(CONFIRM, a, (842, 477), extra=(NAME, BEFORE, AFTER, COUNT))
        time.sleep(.5)
    (_, after, _), a = verify(r, CONFIRM, lambda a: checkout(r, a, item, before, qty))
    key = "season_exchange_"+item.key
    r.progress.record(key, dict(before=before, after=after, quantity=qty, remaining=left-qty))
    r.send(CONFIRM, a, (750, 562), effect=key, extra=(NAME, BEFORE, AFTER, COUNT, UI["cash"]))
    _, a = r.wait(BOUGHT, timeout=50)
    r.send(BOUGHT, a, (637, 560))
    r.wait(STORE)
    time.sleep(.8)
    reconcile(r)
    return qty


def reconcile(r):
    p = r.progress
    info = p.data["observations"][p.effect]
    balance, _ = verify(r, STORE, lambda a: wallet(r, a))
    if balance != info["after"]:
        raise Stop("兑换后活动币变化与记录不一致，停止重复兑换")
    r.ack(dict(after=balance, quantity=info["quantity"]))


def exchange(r):
    r.nav(HUB, (553, 543), STORE)
    time.sleep(.7)
    p = r.progress
    if p.pending:
        reconcile(r)
    for item in ITEMS:
        key = "season_exchange_"+item.key
        if p.done(key):
            if p.data["observations"][key]["remaining"]:
                break
            continue
        column, y = find(r, item)
        item = replace(item, x=column)
        (left, balance), a = verify(r, STORE, lambda a: card(r, a, item, y))
        if left == 0:
            continue
        qty = trade(r, item, y, a, left, balance) if balance >= item.price else 0
        if qty < left:
            p.record("saving", dict(item=item.key, left=left-qty, coins=balance-item.price*qty))
            break
    r.nav(STORE, (1223, 105), HUB)
