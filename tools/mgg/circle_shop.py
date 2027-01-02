"""One Circle-ticket draw, then one five-coin exchange, gated by daily missions."""
import time

from circle_tasks import DAY, WEEK, DRAW, TRADE, find_card, stable_page
from runner import Stop, log

GACHA = "gacha circle_gacha"
SINGLE = GACHA + " draw_one draw_ticket"
DRAW_OK = "short_confirm draw_confirm draw_cost draw_submit"
DRAW_RESULT = "draw_result draw_top"
SHOP = "exchange circle_tab"
TICKET = SHOP + " ticket_offer circle_coin ticket_bar"
TRADE_OK = "trade_check trade_ticket trade_coin trade_one trade_submit"
TICKETS = (979, 13, 63, 43)
COINS = (1184, 111, 71, 40)
DRAW_TAG = "circle_draw"
TRADE_TAG = "circle_trade"


def check_cost(r, a, amount, cost, y):
    """Verify actual before/after balances, not just the submit button's color."""
    boxes = [(567, y, 48, 38), (852, y, 48, 38)]
    if amount >= 100:
        boxes = [(x-17, t, 82, h) for x, t, _, h in boxes]
    if amount < cost or [r.integer(a, box) for box in boxes] != [amount, amount-cost]:
        raise Stop("社团扣费前后数值不符，取消操作")
    return boxes


def balance(r, page, box):
    previous = None
    for _ in range(5):
        time.sleep(.4)
        _, image = r.wait(page)
        try:
            value = r.integer(image, box)
        except Stop:
            previous = None
            continue
        if value == previous:
            return value, image
        previous = value
    raise Stop("未读到稳定的社团道具数量")


def draw(r, amount, tag=DRAW_TAG):
    _, a = r.nav(SINGLE, (946, 563), DRAW_OK, extra=[TICKETS])
    boxes = check_cost(r, a, amount, 1, 367)
    r.send(DRAW_OK, a, (756, 545), extra=boxes, effect=tag)
    # Movies differ by rarity. The result has a second, paid repeat button.
    team, skip = "draw_team", "draw_skip"
    page, _ = r.wait(DRAW_RESULT, skip, team, timeout=90)
    if page == team:
        page, _ = r.nav(team, (678, 450), DRAW_RESULT, skip, timeout=60, animated=True)
    if page == skip:
        r.nav(skip, (1162, 45), DRAW_RESULT, timeout=45)
    r.nav(DRAW_RESULT, (928, 676), GACHA, timeout=40)


def trade(r, amount, tag=TRADE_TAG):
    _, a = r.nav(TICKET, (310, 419), TRADE_OK, extra=[COINS])
    boxes = check_cost(r, a, amount, 5, 378)
    r.send(TRADE_OK, a, (758, 649), extra=boxes, effect=tag)
    r.wait("received ok", timeout=60)
    r.nav("received ok", (640, 649), SHOP, timeout=40)


def fulfill(r, kind):
    """Enter via the exact task row, and confirm the same row after returning."""
    if kind == DRAW:
        page, box, tag, cost, action = GACHA, TICKETS, DRAW_TAG, 1, draw
    elif kind == TRADE:
        page, box, tag, cost, action = SHOP, COINS, TRADE_TAG, 5, trade
    else:
        raise ValueError("unsupported Circle operation")
    p = r.progress
    if p.done(tag) or p.effect not in (None, tag):
        return
    card = find_card(r, DAY, kind)
    if card is None:
        if p.effect:
            raise Stop("找不到待核对的社团操作，禁止重复提交")
        p.record(tag, "not_listed")
        return
    current, goal = card.row.counts(kind, 1)
    if current == goal:
        r.reconcile(tag, True)
        p.record(tag, "already complete")
        return
    card.challenge(r, kind)
    amount, _ = balance(r, page, box)
    key = tag + "_before"
    if p.effect:
        # A same-session retry or a changed balance is not safe, even when
        # the server's mission UI still displays 0/1.
        if p.data.get("observations", {}).get(key) != amount:
            raise Stop("社团道具数量已变但任务未结算，未重复提交")
        r.reconcile(tag, False)
    if amount < cost:
        log("insufficient", task=tag, available=amount, needed=cost)
        p.record(tag, dict(status="insufficient", available=amount, needed=cost))
        r.nav(page, (53, 35), DAY, timeout=35)
        return "insufficient"
    p.record(key, amount)
    action(r, amount)
    after, _ = balance(r, page, box)
    if after != amount-cost:
        raise Stop("社团道具实际扣减不符，停止重复操作")
    r.nav(page, (53, 35), DAY, timeout=35)
    receipt = find_card(r, DAY, kind)
    if not receipt or receipt.row.counts(kind, 1) != (1, 1):
        raise Stop("未确认社团任务完成，禁止重复消耗")
    r.ack(dict(progress="1/1", before=amount, after=after))
    p.record(tag, "complete")
    return "complete"


def complete(r):
    r.circle_day()
    first = fulfill(r, DRAW)
    purchased = fulfill(r, TRADE)
    if first == "insufficient" and purchased == "complete":
        # Only the ticket we just obtained can unlock this fallback.
        fulfill(r, DRAW)
    r.claim(DAY)
    _, (rows, first_index, total, _) = stable_page(r, DAY)
    r.progress.record("circle_daily", dict(cleared=total == 0, count=total,
                                           first=first_index, visible=[vars(x) for x in rows]))
    log("circle_end", remaining=total)
    r.circle_week()
    r.claim(WEEK)
    r.home(WEEK)
