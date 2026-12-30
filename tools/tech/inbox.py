"""TECH lobby notifications, gifts and mission rewards."""
import time

import cv2

from tech_runtime import Stop, log

# Only inspect known badges. The inventory button at x=690 is intentionally absent.
BADGES = {
    "news": (540, 532), "gift": (615, 532), "circle": (765, 532),
    "mission": (839, 532), "event": (1053, 441), "town": (444, 642),
    "pass": (1044, 542), "challenge": (1254, 441),
    "shop": (1167, 642), "subscription": (1133, 87), "sale": (1243, 87),
}


def badge(a, x, y):
    # A white digit (e.g. 6) leaves less pink inside the season pass dot.
    minimum = 80 if (x, y) == BADGES["pass"] else 95
    patch = a[y-12:y+12, x-20:x+20]
    mask = cv2.inRange(patch, (105, 20, 227), (180, 100, 255))
    for left, top, width, height, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if (13 <= width <= 40 and 13 <= height <= 22 and area >= minimum
                and abs(top+height/2-12) <= 4 and abs(left+width/2-20) <= 6):
            return True
    return False


def visible(a):
    return [name for name, pos in BADGES.items() if badge(a, *pos)]


def home(r):
    _, a = r.wait("home", settle=.65)
    log("home_badges", badges=visible(a))
    return a


NEWS = "info news_x"
GIFTS = "gift_title gift_x"
EMPTY = GIFTS + " gift_empty gift_off"
GIFT_BUTTON = (607, 574, 111, 36)
GIFT_TITLE = (529, 58, 222, 40)
RECEIPT = "mission_reward mission_ok"
CLOCK = "clock_title exp_home"
RULES = "minigame_rules minigame_close"
MINI = "minigame_title quest_back"
CLUB = "club_title club_x"


def news(r):
    r.nav("home mail", (516, 560), NEWS)
    rule, a = r.wait(NEWS+" news_done", NEWS+" news_read", settle=.5)
    if rule.endswith("news_read"):
        title, button = (579, 82, 123, 37), (192, 585, 100, 35)
        if (r.read(a, title, line=True) != "お知らせ"
                or r.read(a, button, line=True) != "一括既読"):
            raise Stop("未确认通知页及一键已读按钮")
        r.send(rule, a, (218, 601), extra=(title, button))
        r.wait(NEWS+" news_done", timeout=35)
    r.nav(NEWS+" news_done", (1145, 102), "home")
    if "news" in visible(home(r)):
        raise Stop("一键已读后通知仍有红点")
    r.progress.record("news", "read")


def gifts(r):
    p = r.progress
    r.nav("home present_btn", (591, 560), GIFTS)
    for _ in range(12):
        rule, a = r.wait(EMPTY, GIFTS, settle=.8)
        if p.pending:
            if not p.effect.startswith("gift_batch_") or p.pending["session"] == r.device.target.created:
                raise Stop("礼物提交记录不符")
            if rule != EMPTY:
                raise Stop("礼物仍在，未重复提交")
            r.ack("empty on re-entry")
        if rule == EMPTY:
            p.record("gifts", "empty")
            r.nav(EMPTY, (973, 79), "home")
            return
        if (r.has(a, "gift_off") or r.has(a, "gift_empty")
                or r.read(a, GIFT_TITLE, line=True) != "プレゼントボックス"
                or r.read(a, GIFT_BUTTON, line=True) != "一括受取"):
            raise Stop("未确认礼物箱及一键领取按钮")
        key = "gift_batch_" + str(len(p.data["verified"]))
        r.send(GIFTS, a, (639, 594), extra=(GIFT_TITLE, GIFT_BUTTON), effect=key)
        result, _ = r.wait(RECEIPT, EMPTY, timeout=45, settle=.5)
        r.ack("received" if result == RECEIPT else "empty after claim")
        if result == RECEIPT:
            r.nav(RECEIPT, (638, 526), GIFTS)
    raise Stop("礼物领取次数超限")


def event(r):
    listing = "quest_back event_title ev_tab"
    r.nav("home home_event", (968, 473), listing, timeout=50)
    _, a = r.wait(listing, settle=.7)
    if badge(a, 899, 138) and r.has(a, "christmas_banner"):
        # View the new event only. No game start, exchange or ticket use.
        rule, _ = r.nav(listing+" christmas_banner", (764, 181), RULES, MINI, timeout=45)
        if rule == RULES:
            r.nav(RULES, (1223, 54), MINI)
        r.nav(MINI, (58, 648), listing, timeout=45)
    r.nav(listing, (58, 650), "home", timeout=45)


def town(r):
    _, a = r.nav("home town_btn", (372, 666), "town house", timeout=45)
    if badge(a, 699, 26) and r.has(a, "clock_btn"):
        r.nav("town house clock_btn", (640, 44), CLOCK)
        r.nav(CLOCK, (139, 649), "home")
    else:
        r.nav("town house", (172, 665), "home")


# Some badges advertise paid offers or upgrades, and stay visible after
# viewing. Open each entry at most once and use only its close/home button.
VIEWS = {
    "challenge": ("challenge_btn", (1174, 475), "challenge_title challenge_tab quest_back", (58, 648)),
    "circle": ("home_circle", (740, 560), CLUB, (1053, 107)),
    "shop": ("shop_btn", (1095, 667), "store house", (172, 665)),
    "subscription": ("home_sub", (1092, 127), "goods goods_x", (1222, 103)),
}


def cleanup(r):
    p = r.progress
    for name in ("news", "event", "town", *VIEWS, "sale"):
        if name != "news" and p.data.get("observations", {}).get(name) == "viewed":
            continue
        frame = home(r)
        if name not in visible(frame):
            continue
        # Seasonal banners can displace either promotional shortcut. A badge
        # at the old coordinates alone does not identify its destination.
        icon = {"sale": "home_flash", "subscription": "home_sub"}.get(name)
        if icon and not r.has(frame, "home " + icon):
            p.record(name, "skipped: shortcut changed")
            continue
        if name == "news":
            news(r)
            continue
        if name == "event":
            event(r)
        elif name == "town":
            town(r)
        elif name == "sale":
            # Flash Sale has its own guarded TAP TO CLOSE handler in wait().
            _, a = r.wait("home home_flash", timeout=6)
            r.send("home home_flash", a, (1199, 123))
            time.sleep(1)
            r.wait("home", settle=1)
        else:
            icon, xy, page, back = VIEWS[name]
            r.nav("home "+icon, xy, page, timeout=45)
            r.nav(page, back, "home", timeout=45)
        p.record(name, "viewed")


PASS = "pass_title quest_back"
PASS_TITLE = (62, 8, 175, 37)
PASS_BUTTON = (1078, 637, 165, 39)


def claim_pass(r, a):
    if (not badge(a, 1256, 630) or not r.has(a, PASS+" pass_claim")
            or r.read(a, PASS_TITLE, line=True) != "シーズンパス"
            or r.read(a, PASS_BUTTON, line=True) != "報酬一括受け取り"):
        raise Stop("未确认通行证奖励按钮")
    r.send(PASS+" pass_claim", a, (1153, 657), extra=(PASS_TITLE, PASS_BUTTON),
           effect="pass_batch_" + str(len(r.progress.data["verified"])))


def season_pass(r):
    p = r.progress
    r.nav("home pass_btn", (968, 559), PASS)
    for _ in range(5):
        rule, a = r.wait(PASS+" pass_off", PASS+" pass_claim", settle=.7)
        if p.pending:
            if not p.effect.startswith("pass_batch_") or p.pending["session"] == r.device.target.created:
                raise Stop("通行证提交记录不符")
            if not rule.endswith("pass_off"):
                raise Stop("通行证领取结果待核实，未再次提交")
            r.ack("disabled on re-entry")
        if rule.endswith("pass_off"):
            r.nav(rule, (58, 650), "home")
            p.record("pass", "no remaining rewards")
            return
        claim_pass(r, a)
        r.wait(RECEIPT, timeout=45)
        r.ack("received")
        r.nav(RECEIPT, (638, 526), PASS)
    raise Stop("通行证领奖次数超限")
