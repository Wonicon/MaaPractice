"""Clear available rewards on the regular Mission panel, including rotating tabs."""
import time

import cv2

from tech_runtime import Stop, stable
from inbox import RECEIPT, cleanup, gifts, home, season_pass, visible

PANEL = "missions mission_x"
BULK = (983, 617, 112, 43)
TITLE = (574, 39, 131, 39)
SIDEBAR = (164, 92, 210, 461)


def targets(a):
    # Compute positions from badges, not row numbers. The sidebar can scroll
    # and a limited tab may only be partially visible at the lower edge.
    mask = cv2.inRange(a[90:554, 338:378], (105, 20, 227), (180, 100, 255))
    return sorted(min(550, int(y)+128)
                  for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]
                  if 11 <= w <= 40 and 6 <= h <= 23 and area >= 45 and x <= 23 <= x+w+4)


def panel(r):
    return r.wait(PANEL+" claim_off", PANEL+" claim", settle=.55)


def collect(r):
    p = r.progress
    rule, a = panel(r)
    seen = set()
    for _ in range(40):
        if rule.endswith(" claim"):
            if (r.read(a, TITLE, line=True) != "ミッション"
                    or r.read(a, BULK, line=True) != "一括受取"):
                raise Stop("未确认任务窗口及一键领取文字")
            key = "mission_batch_" + str(len(p.data["verified"]))
            r.send(rule, a, (1036, 637), extra=(TITLE, SIDEBAR, BULK), effect=key)
            r.wait(RECEIPT, timeout=45)
            r.ack("received")
            r.nav(RECEIPT, (638, 526), PANEL)
            seen.clear()
        elif rows := targets(a):
            y = rows[0]
            if y in seen:
                raise Stop("任务红点仍在，但领取按钮未亮")
            seen.add(y)
            r.send(rule, a, (252, y), extra=(SIDEBAR,))
        else:
            # Scan to the bottom even when the first screen has no markers.
            r.scroll(rule, a, (253, 335), -120)
            time.sleep(.8)
            next_rule, b = panel(r)
            if stable(a, b, SIDEBAR) and not targets(b) and next_rule == rule:
                return
            seen.clear()
            rule, a = next_rule, b
            continue
        time.sleep(.55)
        rule, a = panel(r)
    raise Stop("任务分页或领奖次数超限")


def mission(r):
    p = r.progress
    if p.pending:
        if p.pending["session"] == r.device.target.created:
            raise Stop("需重登核实奖励")
        if p.effect.startswith("gift_batch_"):
            gifts(r)
        elif p.effect.startswith("pass_batch_"):
            season_pass(r)
        elif p.effect.startswith("mission_batch_") or p.effect in ("daily", "weekly"):
            if "mission" in visible(home(r)):
                raise Stop("上次任务领奖仍有红点，未重复提交")
            r.ack("badge cleared on re-entry")
        else:
            raise Stop("未知的待核实操作")
    for _ in range(4):
        r.nav("home mission_btn", (812, 561), PANEL)
        collect(r)
        r.nav(PANEL, (1099, 57), "home")
        if "pass" in visible(home(r)):
            season_pass(r)
        gifts(r)
        cleanup(r)
        remaining = visible(home(r))
        if not {"mission", "gift", "pass", "news"}.intersection(remaining):
            p.record("home_badges", remaining)
            return
    raise Stop("主页任务、通行证或礼物仍有可领标记")
