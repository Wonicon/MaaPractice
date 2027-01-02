"""Limited daily ten-pull. Never accept ticket, gem or step-up offers."""
import re
import time

import cv2

from season import number, verify
from tech_runtime import Stop, stable

PAGE = "gc_history gc_free_gems gc_home"
LIMITED = PAGE+" gc_banner gc_limit gc_zero"
OFFER = LIMITED+" gc_draw"
USED = LIMITED+" gc_used"
RESULT = "gc_result gc_left gc_free_gems quest_back"
# Some ten-pulls use one row and leave the standard lower card strip empty.
SINGLE_ROW = "gc_members gc_reset gc_left gc_free_gems quest_back"
BREAK = "gc_break gc_ok"
CONFIRM = "gc_confirm gc_question gc_accept gc_cancel"
GEMS = (1126, 21, 99, 32)
QUOTA = (1160, 392, 94, 43)
BANNER = (547, 628, 186, 59)
MESSAGE = (483, 245, 314, 33)
BEFORE = (568, 354, 129, 36)
AFTER = (726, 354, 132, 36)


def quota(r, a):
    m = re.fullmatch(r"([1-9][0-9]?0)回", r.read(a, QUOTA, line=True))
    if not m:
        raise Stop("无法确认免费十连剩余次数")
    return int(m[1])


def same_quota(r, before, now):
    return quota(r, before) == quota(r, now)


def offer(r, a):
    labels = [r.read(a, b, line=True) for b in (
        (1198, 539, 50, 28), (1148, 462, 90, 25), (1124, 493, 135, 43), (1081, 360, 176, 28))]
    if labels != ["無料", "1日1回限定", "10回引く", "実行可能ガチャ回数"]:
        raise Stop("免费十连的价格、次数或每日限制不符")
    return number(r, a, GEMS), quota(r, a)


def balance(r, a, box):
    # The two amounts align to opposite edges. Remove only blank margins,
    # retaining every digit and separator, even for a short balance.
    x, y, w, h = box
    field = a[y:y+h, x:x+w]
    left, _, width, height = cv2.boundingRect(cv2.inRange(field, (0, 0, 0), (180, 180, 180)))
    if 13 <= height <= 26 and 0 < width < w // 2:
        start = max(0, left-8)
        box = (x+start, y, min(w, left+width+8)-start, h)
    return number(r, a, box)


def confirmation(r, a):
    labels = [r.read(a, b, line=True) for b in (
        MESSAGE, (565, 277, 151, 33), (470, 355, 58, 34), (695, 513, 137, 38))]
    if labels != ["無料でガチャを10回引けます", "引きますか？", "無償", "ガチャを引く"]:
        raise Stop("未确认免费十连，拒绝抽卡")
    return balance(r, a, BEFORE), balance(r, a, AFTER)


def submit(r, gems, remaining):
    amounts, a = verify(r, CONFIRM, lambda a: confirmation(r, a))
    if amounts != (gems, gems):
        raise Stop("确认框钻石余额或费用不符，拒绝抽卡")
    r.progress.record("free_ten", dict(gems=gems, remaining=remaining))
    r.send(CONFIRM, a, (749, 536), effect="free_ten", extra=(MESSAGE, BEFORE, AFTER))


def find(r):
    """Each wheel notch centres a pool. Stop at the right edge or after a cycle."""
    time.sleep(1)
    _, first = r.wait(PAGE)
    prev = first
    for i in range(25):
        _, a = r.wait(PAGE)
        for rule in (USED, OFFER):
            if r.has(a, rule):
                return rule
        if i and stable(first, a, BANNER) and not stable(prev, a, BANNER):
            return None
        if i == 24:
            return None
        prev = a
        for _ in range(2):
            r.scroll(PAGE, a, (901, 658), -120)
            time.sleep(1)
            _, a = r.wait(PAGE)
            if not stable(prev, a, BANNER):
                break
        else:
            return None


def receipt(r, rule, box):
    def read(a):
        text = r.read(a, box, line=True)
        m = re.fullmatch(r"(?:あと)?(\d+)回", text)
        if not m:
            raise Stop("免费十连余次数无法确认")
        return number(r, a, GEMS), int(m[1])

    (gems, remaining), _ = verify(r, rule, read)
    old = r.progress.data["observations"]["free_ten"]
    if gems != old["gems"] or remaining != old["remaining"]-10:
        raise Stop("免费十连结算不符，保留记录，不重复抽取")
    r.ack(dict(gems=gems, remaining=remaining))


def finish(r):
    for _ in range(12):
        rule, a = r.wait(RESULT, SINGLE_ROW, BREAK, "gc_skip", "gc_skip_icon gc_skip_text",
                         timeout=100, settle=.5)
        if rule in (RESULT, SINGLE_ROW):
            receipt(r, rule, (1089, 488, 151, 46))
            r.nav(rule+" ev_story_home", (139, 648), "home", timeout=50)
            return
        r.send(rule, a, (637, 630) if rule == BREAK else (1187, 32))
        time.sleep(1.5)
    raise Stop("免费十连结果未确认")


def run(r):
    p = r.progress
    if p.done("free_ten"):
        return
    r.nav("home gc_button", (912, 667), PAGE, timeout=50)
    rule = find(r)
    if p.pending:
        if p.effect != "free_ten" or rule != USED:
            raise Stop("上次免费十连未核实，不重复提交")
        receipt(r, USED, QUOTA)
    elif rule == OFFER:
        (gems, remaining), a = verify(r, OFFER, lambda a: offer(r, a))
        r.send(OFFER, a, (1192, 517), animated=True,
               extra=((1201, 542, 42, 22), (1086, 363, 162, 23), QUOTA, GEMS))
        submit(r, gems, remaining)
        return finish(r)
    else:
        p.record("free_ten", "already drawn" if rule == USED else "not found")
    r.nav(PAGE, (139, 650), "home", timeout=50)
