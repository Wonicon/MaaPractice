"""Daily and weekly bulk claims. Do not enter limited or event missions."""
import time

from tech_runtime import Stop

PANEL = "missions mission_x"
DAY = PANEL+" md weekly_btn"
WEEK = PANEL+" mw"
BULK = (983, 617, 112, 43)
TITLE = (574, 39, 131, 39)
TABS = {DAY: ((205, 110, 115, 41), "デイリー", "daily"),
        WEEK: ((184, 184, 149, 45), "ウィークリー", "weekly")}


def claim(r, tab):
    box, label, effect = TABS[tab]
    _, a = r.wait(tab+" claim")
    if (r.read(a, TITLE, line=True) != "ミッション" or r.read(a, box, line=True) != label
            or r.read(a, BULK, line=True) != "一括受取"):
        raise Stop("任务类型或一键领取文字复核失败")
    r.send(tab+" claim", a, (1036, 637), extra=(TITLE, box, BULK), effect=effect)


RECEIPT = "mission_reward mission_ok"


def settle(r, tab):
    effect = TABS[tab][2]
    if r.progress.effect != effect:
        raise Stop("任务领取进度不符")
    r.wait(RECEIPT, timeout=45)
    r.ack("received")
    r.nav(RECEIPT, (638, 526), tab)


def visit(r, tab):
    effect = TABS[tab][2]
    p = r.progress
    time.sleep(.5)
    rule, _ = r.wait(tab+" claim_off", tab+" claim")
    if p.effect == effect:
        if p.pending["session"] == r.device.target.created:
            raise Stop("领取提交后需要重登确认")
        r.ack("no remaining claim" if rule.endswith("claim_off")
              else "unconfirmed after reconnect")
    if not p.done(effect):
        if rule.endswith("claim_off"):
            p.record(effect, "nothing to collect")
            return
        claim(r, tab)
        settle(r, tab)
        time.sleep(.6)
        next_rule, _ = r.wait(tab+" claim_off", tab+" claim")
        p.record(effect, "nothing left" if next_rule.endswith("claim_off") else "more available")


def mission(r):
    rule, _ = r.nav("home mission_btn", (812, 561), DAY, WEEK)
    if rule == WEEK and r.progress.effect != "weekly":
        r.nav(WEEK, (260, 133), DAY)
    if r.progress.effect != "weekly":
        visit(r, DAY)
    r.nav(DAY, (259, 206), WEEK)
    visit(r, WEEK)
    r.nav(WEEK, (1099, 57), "home")
