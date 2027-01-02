"""January 2027 seven-day missions. Claim rewards, surface new challenges."""
from datetime import datetime
import time

from free_ten import JST
from runner import Stop, log

PANEL = "missions days_event"
LIST = "days_list days_close"
RECEIPT = "received ok"
END = datetime(2027, 1, 12, 4, tzinfo=JST)


def tabs(a):
    for day in range(1, 8):
        x = 467 + 121*(day-1)
        lock = a[285:296, x+39:x+60]
        if ((lock[:, :, 2] > 150) & (lock[:, :, 0] < 130)).sum() >= 8:
            break
        label = a[265:285, x-29:x+29]
        clear = ((label[:, :, 0] > 190) & (label[:, :, 2] < 90)).sum() > 360
        yield day, x, clear


def run(r):
    if datetime.now(JST) >= END:
        r.progress.record("new_year", "expired")
        return
    _, a = r.wait("gift mission")
    if not r.has(a, "days_icon"):
        r.progress.record("new_year", "calendar not found")
        return
    r.nav("gift mission days_icon", (165, 165), LIST)
    # The list frame and close button appear before the event artwork.
    for _ in range(10):
        time.sleep(.35)
        _, a = r.wait(LIST)
        if r.has(a, "days_newyear"):
            break
    else:
        r.progress.record("new_year", "banner not found")
        r.nav(LIST, (640, 649), "gift mission")
        return
    r.nav(LIST+" days_newyear", (810, 198), PANEL)
    time.sleep(1)
    _, a = r.wait(PANEL)
    remaining = []
    for day, x, clear in tabs(a):
        if not clear:
            r.send(PANEL, r.device.capture(), (x, 299))
            time.sleep(.8)
            page, b = r.wait(PANEL+" days_claim", PANEL+" days_off")
            if b[305, x-40].min() < 175:
                raise Stop("七日任务未切换到目标日期")
            if page.endswith("days_claim"):
                r.send(page, b, (1151, 664))
                r.wait(RECEIPT, timeout=35)
                for _ in range(4):
                    state, b = r.wait(RECEIPT, PANEL+" days_off")
                    if state != RECEIPT:
                        break
                    r.send(RECEIPT, b, (640, 649))
                    time.sleep(2)
                else:
                    raise Stop("七日奖励弹窗过多")
            clear = any(i == day and done for i, _, done in tabs(b))
        r.progress.record(f"day_{day}", "clear" if clear else "challenge remaining")
        if not clear:
            remaining.append(day)
    if remaining:
        log("calendar_challenges", days=remaining)
        raise Stop(f"新年七日任务还有挑战，请核对第 {remaining} 天")
    r.home(PANEL+" house")
