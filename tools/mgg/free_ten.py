"""Limited year-end banner. The zero-gem button submits immediately."""
from datetime import datetime, timedelta, timezone
import time

from runner import Stop, log

JST = timezone(timedelta(hours=9))
END = datetime(2027, 1, 9, 4, tzinfo=JST)
PAGE = "gacha house"
EVENT = PAGE + " ten_event ten_banner ten_until ten_reset"
FREE = EVENT + " ten_button ten_free ten_zero"
USED = EVENT + " ten_used"
RESULT = "draw_result ten_top"
TAG = "free_ten"


def active(now=None):
    return (now or datetime.now(JST)) < END


def daily_steps(steps):
    return steps if active() else tuple(s for s in steps if s != TAG)


def leave(r):
    # The home icon is translucent over a movie.
    r.nav(PAGE, (1089, 35), "gift mission", animated=True, timeout=30)


def state(r, a):
    if not r.has(a, EVENT):
        return "unknown"
    until = r.v.read(a, (312, 538, 256, 29), line=True)
    if until != (END - timedelta(minutes=1)).strftime("%Y/%m/%d%H:%Mまで"):
        return "unknown"
    if r.has(a, USED):
        return "used"
    if not r.has(a, FREE):
        return "unknown"
    if r.v.read(a, (1146, 580, 36, 27), line=True) != "0":
        return "unknown"
    return "free"


def finish_movie(r):
    page, a = r.wait(RESULT, "draw_team", "draw_skip", timeout=90)
    if page == "draw_team":
        page, a = r.nav(page, (678, 450), RESULT, "draw_skip", animated=True, timeout=60)
    # Newly acquired characters can each show an additional introduction.
    for _ in range(12):
        if page == RESULT:
            r.nav(RESULT, (1163, 675), PAGE, timeout=40)
            return
        r.send("draw_skip", a, (1162, 45))
        time.sleep(2)
        page, a = r.wait(RESULT, "draw_skip", timeout=90)
    raise Stop("免费十连演出未结束")


def run(r):
    p = r.progress
    if p.done(TAG):
        return
    if not active():
        if p.pending:
            r.ack("expired, unconfirmed")
        p.record(TAG, "expired")
        return
    r.nav("gift mission", (1105, 674), PAGE, timeout=30)
    time.sleep(2)
    _, a = r.wait(PAGE)
    status = state(r, a)
    time.sleep(.5)
    _, a = r.wait(PAGE)
    if state(r, a) != status:
        status = "unknown"
    if p.pending:
        if p.effect != TAG or status != "used":
            raise Stop("免费十连提交结果未确认，不重复抽取")
        r.ack("disabled on re-entry")
    elif status == "free" and active():
        r.send(FREE, a, (1197, 560), extra=[(1106, 581, 135, 25)], effect=TAG)
        finish_movie(r)
        _, a = r.wait(USED, timeout=20)
        if state(r, a) != "used":
            raise Stop("免费十连结算后未能核实已抽状态")
        r.ack("result and disabled button")
    else:
        p.record(TAG, status)
        log("skip", task=TAG, reason=status)
    leave(r)
