"""Identify a task by title, fraction and action in one Circle mission card."""
from dataclasses import dataclass
import re
import time
import unicodedata

import numpy as np

from runner import Stop, WORDS, log

DAY = "missions circle_label cd"
WEEK = "missions circle_label cw"
DRILL = re.compile(r"戦術演習に([15])回挑戦する")
MAZE = re.compile(r"メイズ探索を([1-9]\d?)回行う")
DRAW = re.compile(r"サークルガチ[ャヤ]を(1|10)回引く")
TRADE = re.compile(r"サークル交換所でアイテムを(1|3|10)回購入する")
VISIT = re.compile("サークル画面に移動する")
KINDS = (VISIT, DRILL, MAZE, DRAW, TRADE)
TOP, BOTTOM, PITCH = 237, 624, 119


@dataclass(frozen=True)
class Row:
    title: str
    progress: str
    action: str

    def counts(self, kind, target=None):
        title = kind.fullmatch(self.title)
        numbers = re.fullmatch(r"([0-9]{1,2})/([1-9][0-9]?)", self.progress)
        if not title or not numbers:
            raise Stop(f"社团任务进度无法核对 {self}")
        current, goal = map(int, numbers.groups())
        if int(title[1]) != goal or (target is not None and goal != target) or current > goal:
            raise Stop(f"社团任务目标和进度矛盾 {self}")
        if self.action != ("挑戦" if current < goal else "受取"):
            raise Stop(f"社团任务按钮和进度矛盾 {self}")
        return current, goal


def known(title):
    return any(kind.fullmatch(title) for kind in KINDS)


@dataclass
class Card:
    row: Row
    top: int
    image: np.ndarray
    page: str = DAY

    def challenge(self, r, kind):
        current, goal = self.row.counts(kind, None if kind == MAZE or self.page == WEEK else 1)
        if kind not in (DRAW, TRADE, MAZE) or current >= goal:
            raise Stop("没有可执行的社团任务")
        y = self.top
        rects = [(184, y+7, 467, 39), (475, y+72, 100, 34), (1100, y+37, 78, 37)]
        r.send(self.page, self.image, (1140, y+55), extra=rects)


def spans(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)
    return [(int(a), int(b)) for a, b in edges if b-a > 5]


def layout(image):
    """Use panel edges only to locate rows. A missing OCR hit is never a skip."""
    area = image[TOP:BOTTOM]
    cards = spans(area[:, 741:749].min(axis=2).mean(axis=1) > 219)
    rows = [TOP+a for a, b in cards if 108 <= b-a <= 115]
    rail = area[:, 1244:1257]
    thumb = spans(((rail[:, :, 0] > 210) & (rail[:, :, 2] < 80)).sum(axis=1) > 2)
    if not thumb and rows and len(cards) == len(rows) and abs(rows[0]-TOP) <= 2:
        return rows, 0, len(rows), True
    if len(thumb) != 1 or not rows:
        raise Stop("社团任务列表未就绪，无法确认是否已读完")
    start, end = thumb[0]
    # The thumb is proportional to the visible content. Indexing each card
    # detects a skipped row or a lost swipe before accepting an absent mission.
    scale = len(area)/(end-start)
    total = round((len(area)*scale+7)/PITCH)
    first = round((start*scale + rows[0]-TOP)/PITCH)
    if not 4 <= total <= 20 or first+len(rows) > total:
        raise Stop("社团任务滚动位置不明确")
    return rows, first, total, end >= len(area)-2


def read_page(v, image, page):
    if page not in (DAY, WEEK) or not all(v.match(image, k) for k in page.split()):
        raise Stop("未确认社团任务页")

    def read(roi):
        return unicodedata.normalize("NFKC", v.read(image, roi, line=True)).replace(" ", "")

    for name in page.split():
        roi, pattern = WORDS[name]
        if not re.fullmatch(pattern, read(roi)):
            raise Stop("社团任务标题或周期不符 " + name)
    if v.match(image, "mission_clear"):
        roi, pattern = WORDS["weekly_clear" if page == WEEK else "mission_clear"]
        if not re.fullmatch(pattern, read(roi)):
            raise Stop("社团完成提示未能核对")
        return (), 0, 0, True
    tops, first, total, bottom = layout(image)
    rows = []
    for y in tops:
        title = read((184, y+7, 310, 39))
        if not known(title):
            title = read((184, y+7, 467, 39))
        fraction = read((475, y+72, 100 if page == WEEK else 70, 34))
        if not re.fullmatch(r"\d+/\d+", fraction):
            # The pink 2/2 loses confidence with too much white padding.
            fraction = read((482, y+77, 64 if "10回" in title else 49, 25))
        rows.append(Row(title, fraction, read((1100, y+37, 78, 37))))
    return tuple(rows), first, total, bottom


def stable_page(r, page):
    previous = None
    for _ in range(5):
        time.sleep(.27)
        _, image = r.wait(page)
        try:
            current = read_page(r.v, image, page)
            if previous == current:
                return image, current
            previous = current
        except Stop as exc:
            previous = None
            log("circle_read_retry", reason=str(exc))
    raise Stop("社团任务连续两帧未能确认，未出击")


def find_card(r, page, kind, *, snapshot=None):
    if page != DAY and not (page == WEEK and kind in (MAZE, TRADE, DRAW)):
        raise Stop("不支持该社团任务")
    seen = {}
    size = None
    for _ in range(8):
        image, (rows, first, total, bottom) = snapshot or stable_page(r, page)
        snapshot = None
        if size is not None and size != total:
            raise Stop("社团任务列表发生变化")
        size = total
        for index, row in enumerate(rows, first):
            if seen.setdefault(index, row) != row:
                raise Stop("社团任务滚动后出现冲突")
        log("circle_read", period="daily" if page == DAY else "weekly", first=first, total=total, bottom=bottom,
            rows=[vars(row) for row in rows])
        matches = [(j, row) for j, row in enumerate(rows) if kind.fullmatch(row.title)]
        if len(matches) == 1:
            j, row = matches[0]
            return Card(row, layout(image)[0][j], image, page)
        if len(matches) > 1:
            raise Stop("同类社团任务重复，未操作")
        if bottom and set(seen) == set(range(total)):
            if all(known(row.title) for row in seen.values()):
                return None
            raise Stop("存在未识别的社团任务，未操作")
        # Swipe only in the inert central strip, never on a challenge or claim button.
        if bottom:
            r.send(page, image, (684, 297), swipe=(684, 447, 480))
        else:
            r.send(page, image, (684, 515), swipe=(684, 365, 480))
        time.sleep(1.6)
    raise Stop("社团任务列表未完整读完，未操作")


def scan_drills(r):
    card = find_card(r, DAY, DRILL)
    if card is None:
        return dict(status="not_listed", progress=None, need=0)
    current, goal = card.row.counts(DRILL, 1)
    return dict(status=card.row.action, progress=card.row.progress, need=goal-current)
