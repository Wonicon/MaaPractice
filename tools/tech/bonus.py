"""Login-only receipts. OCR the page once, then bind the click to the same text."""
from contextvars import ContextVar
from functools import lru_cache
import re
import time
import unicodedata

import cv2
from maa.pipeline import JOCR

from device import check_job
from tech_runtime import ASSETS, crop


# The OCR result is valid for exactly one synchronous send, including its
# final pre-click capture. No stale rule can match outside this scope.
_guard = ContextVar("login_bonus", default=None)
_risk = re.compile(
    r"購入|課金|有償|DMM|消費|支払|決済|交換|キャンセル|いいえ|取り消|ガチャ|"
    r"スキップ|もう一度|出撃|回復する|確認|しますか|削除する|削除します|SALE|CANCEL|BUY|[?￥¥]")
_expired = re.compile(r"期限切れ|期限(?:が|を)?(?:切れ|過ぎ|超え)(?:た|ました)|失効しました")
_reward = re.compile(r"(?:以下の|次の)?アイテムを(?:獲得し|受け取り)ました[。!]?")


def _lines(r, image):
    job = r.tasker.post_recognition("OCR", JOCR(roi=(0, 0, 1280, 720)), image)
    try:
        results = check_job(job).get().nodes[0].recognition.all_results
        return [(item.text, tuple(item.box), item.score) for item in results if item.score >= .55]
    finally:
        if job.done:
            r.tasker.clear_cache()


def _center(box):
    x, y, w, h = box
    return x+w//2, y+h//2


@lru_cache(None)
def _ok_template():
    path = ASSETS / "tech_popup_expedition_accept_ok.png"
    template = cv2.imread(str(path))
    if template is None:
        raise FileNotFoundError(path)
    return template


def _ok(image):
    """A two-button dialog puts OK off centre. Reject it even if OCR missed Cancel."""
    template = _ok_template()
    area = image[345:660, 280:1000]
    scores = cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .77:
        return None
    box = (280+x, 345+y, *template.shape[1::-1])
    if abs(_center(box)[0]-640) > 20:
        return False
    scores[max(0,y-8):y+9, max(0,x-8):x+9] = 0
    return box if scores.max() < .75 else False


def _choose(image, lines):
    lines = [(re.sub(r"\s", "", unicodedata.normalize("NFKC", t)).upper(), b, s)
             for t, b, s in lines]
    # Daily and seasonal login characters ask questions on the right.
    # Exempt only that dialogue, and only with a matching calendar/receipt.
    risks = [(t, b) for t, b, _ in lines if _risk.search(t)]
    if any(x < 900 or y < 480 or not re.fullmatch(r"[・.]*ん[?]お礼なんて?いいって[・.。]*|(?:元手にこれ、使って|寒くはない)[?]", t)
           for t, (x, y, _, _) in risks):
        return None
    ok = _ok(image)
    if ok is False:
        return None
    confident = [(text, box) for text, box, score in lines if score >= .87]
    if ok and not any(text == "OK" and abs(_center(box)[0]-660) <= 32
                      and abs(_center(box)[1]-_center(ok)[1]) <= 12 for text, box in confident):
        return None
    # A seasonal calendar can merge its background text into the receipt.
    # Require both fixed labels and the reward sentence before tapping.
    if not ok:
        header = next((b for t, b in confident if t == "GETREWARD"
                       and 600 <= _center(b)[0] <= 680 and 60 <= _center(b)[1] <= 140), None)
        tap = next((b for t, b in confident if t == "TAPTONEXT"
                    and 600 <= _center(b)[0] <= 680 and 655 <= _center(b)[1] <= 700), None)
        if header and tap and any(t.endswith("アイテムを獲得しました")
                                  and 150 <= _center(b)[1] <= 268 for t, b in confident):
            # TAP pulses. Recheck and tap the static reward line instead.
            receipt = (510, 211, 258, 28)
            return "bonus_tap", receipt, (header, receipt)
    if risks and (ok or sum(bool(re.fullmatch(r'[1-9][0-9]?日目', t)) for t, _ in confident) < 4):
        return None
    days, headers, expiry = {}, [], []
    for text, box in confident:
        x, y = _center(box)
        if 460 <= x <= 840 and 150 <= y <= 268 and _reward.fullmatch(text):
            if ok:
                return "bonus_reward", ok, (ok, box)
            return "bonus_reward", box, (box,)
        if 28 <= x <= 862 and 308 <= y <= 620 and re.fullmatch(r"[1-9][0-9]?日目", text):
            days[text] = box
        if y < 360 and ("ログインボーナス" in text or "LOGINBONUS" in text):
            headers.append(box)
        if 310 <= x <= 970 and 80 <= y <= 470:
            expiry.append((text, box))
    body = "".join(t for t, _ in expiry)
    if ok and "アイテム" in body and _expired.search(body):
        return "bonus_expired", ok, (ok, *(box for _, box in expiry))
    if not ok and days and (headers or len(days) >= 2):
        labels = list(days.values())
        # Today's badge bounces and changes color. Prefer two unhighlighted
        # day labels so the pre-click comparison stays on static text.
        if len(labels) > 2:
            labels.sort(key=lambda b: cv2.mean(crop(image, b))[1], reverse=True)
            return "bonus_day", labels[0], tuple(labels[:2])
        return "bonus_day", labels[0], (labels[0], (headers or labels[1:])[0])
    return None


def match(name, image):
    guard = _guard.get()
    if not guard or guard[0] != name:
        return False
    _, ref, areas = guard
    has_ok = name == "bonus_expired" or (name == "bonus_reward" and len(areas) == 2)
    if _ok(image) != (areas[0] if has_ok else None):
        return False
    if has_ok:
        # A new secondary action beside OK invalidates the original OCR decision.
        _, y, _, h = areas[0]
        for x in (367, 730):
            side = (x, y, 178, h)
            if cv2.absdiff(crop(ref, side), crop(image, side)).mean() >= 5:
                return False
    for area in areas:
        old, new = crop(ref, area), crop(image, area)
        if not old.size or old.std() < 10 or cv2.absdiff(old, new).mean() >= 6:
            return False
    return True


def dismiss(r, a):
    if r.overlay(a):
        return False
    lines = _lines(r, a)
    action = _choose(a, lines)
    # Sample the blinking TAP TO NEXT prompt only on a reward screen.
    for delay in (.35, .55, .7):
        if action or not any("".join(t.split()).upper() == "GETREWARD" for t, _, _ in lines):
            break
        time.sleep(delay)
        a = r.device.capture()
        if r.overlay(a):
            return False
        lines = _lines(r, a)
        action = _choose(a, lines)
    if not action:
        return False
    rule, target, areas = action
    token = _guard.set((rule, a, areas))
    try:
        if not match(rule, a):
            return False
        r.send(rule, a, _center(target), extra=areas)
        return True
    finally:
        _guard.reset(token)
