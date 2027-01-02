"""Daily attribute towers. Never challenge the unrestricted tower."""
import re
import time

from runner import Stop, log

MAP = "sim_title sim_rank"
FLOOR = "sim_title sim_now"
PREP = "sim_prep sim_allowed attack"
COUNT = (1082, 623, 158, 30)
LABEL = (708, 141, 489, 39)
LABEL_PADDED = (708, 139, 489, 44)
STAGE = (125, 226, 78, 42)


def read(r, rule):
    last = None
    for _ in range(8):
        time.sleep(.4)
        _, a = r.wait(rule)
        count = re.fullmatch(r"本日あと(10|[0-9])回", r.v.read(a, COUNT, line=True))
        prep = rule == PREP
        title = r.v.read(a, LABEL if prep else STAGE, line=True)
        if prep and not title:
            # Some two-digit stage labels need a few more pixels above/below.
            title = r.v.read(a, LABEL_PADDED, line=True)
        level = re.fullmatch(r"[ァ-ヿー]+シミ[ュユ]レートSTAGE([0-9]{1,3})" if prep
                             else r"([0-9]{1,3})", title)
        if count and level:
            pair = int(level[1]), int(count[1])
            if pair == last:
                return pair, a
            last = pair
        else:
            last = None
    raise Stop("模拟战层数或本日余次不明")


def climb(r, slot):
    p = r.progress
    (stage, left), a = read(r, FLOOR)
    if p.pending:
        name, index, before, remaining = p.effect.split(":")
        if name != "sim" or index != str(slot) or (stage, left) != (int(before)+1, int(remaining)-1):
            raise Stop("上次模拟战进度待核实")
        r.ack("verified on re-entry")
    log("simulation", slot=slot, stage=stage, left=left)
    while left:
        r.send(FLOOR+" sim_prepare", a, (1160, 678), extra=[COUNT, STAGE])
        pair, a = read(r, PREP)
        if pair != (stage, left):
            raise Stop("模拟战出击余次或楼层不一致")
        r.send(PREP, a, (1163, 677), extra=[LABEL, COUNT], effect=f"sim:{slot}:{stage}:{left}")
        r.wait("report next", timeout=180)
        r.nav("report next", (1156, 665), FLOOR, timeout=45)
        pair, a = read(r, FLOOR)
        if pair != (stage+1, left-1):
            raise Stop(f"模拟战进度异常 {stage}/{left} -> {pair}")
        stage, left = pair
        r.ack(dict(stage=stage, left=left))
    p.record(f"tower_{slot}", dict(stage=stage, left=left))
    r.nav(FLOOR, (54, 35), MAP)


SLOTS = ((605, 425), (1221, 425), (605, 555), (1221, 555))


def available(a, x, y):
    # The vertical strip around the arrow is white only for open towers.
    white = (a[y-45:y+45, x-16:x+16].min(axis=2) > 200).mean()
    if .1 < white < .55:
        raise Stop("模拟战入口状态不明")
    return white >= .55


def run(r):
    p = r.progress
    slots = list(range(len(SLOTS)))
    if p.pending:
        first = int(p.effect.split(":")[1])
        slots.remove(first)
        slots.insert(0, first)
    for slot in slots:
        x, y = SLOTS[slot]
        time.sleep(.8)
        _, a = r.wait(MAP)
        if not available(a, x, y):
            if p.pending:
                raise Stop("待核实的模拟战入口未开放")
            p.record(f"tower_{slot}", "locked")
            continue
        r.send(MAP, a, (x, y), extra=[(x-16, y-45, 32, 90)])
        climb(r, slot)
