"""Techcronoss on raw 1280x720 frames. All waits and clicks share the same interrupts."""
import json
import os
from pathlib import Path
import time

import cv2
from maa.resource import Resource
from maa.tasker import Tasker

from device import ROOT, SIZE, Stalled, MaaJobFailed, check_job, gui
from legacy import legacy_input, over_window
from lifecycle import Game, check_cancel
from vision import Vision, crop, fingerprint

TECH = Game("techcronoss.exe", "UnityWndClass", ("テクロノスX",),
            "dmmgameplayer://play/ACL/techcronossx_cl/cl/win")
STEPS = ("login", "stone", "reinforce", "raid", "expedition", "free_ten", "mission")
OUT = ROOT / "debug/tech"
ASSETS = ROOT / "resource_tech/image"
ANCHORS = json.loads(Path(__file__).with_name("anchors.json").read_text("utf8"))
TITLE = "title title_menu"
NETWORK = "network network_x"
POPUPS = {"raid_talk guide_mirai": (359, 545),
          "raid_hint1 raid_hint_face": (537, 480),
          "challenge_talk guide_mirai": (359, 545),
          "sale tap_close": (640, 676), "player_rank rank": (600, 646),
          "expiry_title expiry_close expiry_ok": (933, 85)}


class Stop(RuntimeError):
    pass


class WaitExpired(Stop):
    pass


class Disconnected(WaitExpired):
    """Recognized server error that explicitly returns to the title screen."""


class Interrupted(Stop):
    """The foreground changed before submission. Never reuse the old coordinates."""


def log(event, **fields):
    line = json.dumps(dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), event=event, **fields),
                      ensure_ascii=False)
    print(line, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "events.jsonl").open("a", encoding="utf8") as f:
        print(line, file=f)


def stable(a, b, rect):
    return cv2.absdiff(crop(a, rect), crop(b, rect)).mean() < 7


def anchor(a, key):
    rect, bits, avg = ANCHORS[key]
    actual, color = fingerprint(a, rect)
    distance = (int(bits, 16) ^ int(actual, 16)).bit_count()
    return (max(abs(u-v) for u, v in zip(color, avg)) <= 16
            and distance <= (19 if key in ("rank", "sale", "tap_close") else 12))


class Runner:
    read = Vision.read

    def __init__(self, device, progress):
        self.device, self.progress = device, progress
        resource = Resource()
        resource.use_cpu()
        for folder in ("resource", "resource_tech"):
            check_job(resource.post_bundle(ROOT / folder))
        self.tasker = Tasker()
        if not self.tasker.bind(resource, device.ctrl):
            raise Stop("无法绑定 Techcronoss 资源")
        self.popup_hits = 0
        self.last_popup = None
        self.wait_interrupt = None

    def match(self, a, name):
        if name.startswith("fs_"):
            import stone
            return stone.match(name, a)
        if name.startswith("tr_"):
            import training
            return training.match(name, a)
        if name == "home":
            return anchor(a, name) and anchor(a, "mail")
        return anchor(a, name)

    def has(self, a, rule):
        return all(self.match(a, key) for key in rule.split())

    def overlay(self, a):
        if self.has(a, NETWORK):
            return NETWORK
        for rule in POPUPS:
            if self.has(a, rule):
                return rule
        if self.has(a, "loading"):
            return "loading"
        if self.has(a, "toast") or self.has(a, "mission_toast") or self.has(a, "event_toast"):
            return "toast"
        return None

    def clear_popup(self, rule, a):
        # A popup never consumes or resolves the underlying transaction.
        if rule == self.last_popup and time.monotonic()-self.popup_time < 2:
            return
        if self.popup_hits >= 12:
            raise Stop("弹窗重复出现，已停止")
        try:
            self._click(rule, a, POPUPS[rule], (), None, True, popup=True)
        except Interrupted as exc:
            log("popup_recheck", rule=rule, reason=str(exc))
            return
        self.last_popup, self.popup_time = rule, time.monotonic()
        self.popup_hits += 1
        log("popup_closed", rule=rule, pending=self.progress.effect)
        time.sleep(.45)
        return True

    def wait(self, *rules, timeout=25, extend_loading=True, settle=0):
        deadline = time.monotonic()+timeout
        inspect_after = time.monotonic()+2
        extended = False
        candidate = None
        while True:
            check_cancel()
            a = self.device.capture()
            top = self.overlay(a)
            if top:
                candidate = None
            if top in POPUPS:
                if self.clear_popup(top, a):
                    deadline = max(deadline, time.monotonic()+8)
            elif top == NETWORK and NETWORK not in rules:
                raise Disconnected("通信失败，需要返回标题")
            elif top == "loading":
                if extend_loading and not extended:
                    extended = True
                    deadline = max(deadline, time.monotonic()+75)
                    log("loading")
            else:
                for rule in rules:
                    if (not top or rule == top) and self.has(a, rule):
                        if candidate != rule:
                            candidate, since = rule, time.monotonic()
                        if not settle or time.monotonic()-since >= settle:
                            return rule, a
                        break
                else:
                    candidate = None
                if not top and self.wait_interrupt and time.monotonic() >= inspect_after:
                    self.wait_interrupt(self, a)
                    inspect_after = time.monotonic()+4
            if time.monotonic() >= deadline:
                cv2.imwrite(str(OUT / "timeout.png"), a)
                raise WaitExpired(f"等待页面超时 {rules}")
            time.sleep(.22)

    def send(self, rule, ref, xy, *, extra=(), effect=None, animated=False):
        """Re-evaluate the original guards after a late popup, never rebase a price/count."""
        for attempt in range(3):
            try:
                return self._click(rule, ref, xy, extra, effect, animated)
            except Interrupted as exc:
                if rule.startswith("bonus_") and effect is None:
                    # The reward may have just covered its calendar. Discard
                    # this OCR guard and let lobby identify the new page.
                    raise
                if attempt == 2 or self.progress.pending and effect:
                    raise
                log("unsent", rule=rule, reason=str(exc))
                current = self.device.capture()
                top = self.overlay(current)
                if top in POPUPS or top in ("toast", "loading"):
                    if top in POPUPS:
                        self.clear_popup(top, current)
                    _, current = self.wait(rule)
                elif top == NETWORK:
                    raise WaitExpired("提交前通信异常") from exc
                if not all(stable(ref, current, rect) for rect in extra):
                    raise Stop("原始数值或商品发生变化，取消操作") from exc
                if not effect and not extra and self.has(current, rule):
                    ref = current
                time.sleep(.25)

    def scroll(self, rule, ref, xy, delta):
        """Position the cursor over the guarded list before sending a wheel notch."""
        self._click(rule, ref, xy, (), None, False, scroll=delta)

    def _click(self, rule, ref, xy, extra, effect, animated, popup=False, scroll=None):
        if not self.has(ref, rule):
            raise Stop("点击依据不匹配 " + rule)
        if os.getenv("TECH_TRACE") == "1":
            cv2.imwrite(str(OUT / ("trace_" + rule.replace(" ", "_") + ".png")), ref)
        x, y = xy
        d = self.device
        client_xy = d.client_point(xy)
        with legacy_input(d.h, client_xy, log, label="Tech") as mouse:
            if not popup:
                self.progress.mark(rule, effect, d.target.created)
            try:
                # TAP TO CLOSE pulses during the input warning. Wait for a
                # fresh match while the same sale banner remains visible.
                deadline = time.monotonic() + 1.8
                while True:
                    start = time.monotonic()
                    a = d.capture()
                    top = self.overlay(a)
                    if (not top or top == rule) and self.has(a, rule):
                        break
                    if not (popup and rule == "sale tap_close" and not top
                            and self.has(a, "sale") and start < deadline):
                        raise Interrupted("复核时页面变化 " + rule)
                    check_cancel()
                    time.sleep(.06)
                changed = [box for box in extra if not stable(ref, a, box)]
                if changed:
                    # The free banner animates behind the translucent quota.
                    # Only navigation to checkout may use a second text check.
                    import free_ten
                    if (effect or rule != free_ten.OFFER or changed != [free_ten.QUOTA]
                            or not free_ten.same_quota(self, ref, a)):
                        raise Stop("提交前复核未通过 " + rule)
                if not animated and not stable(ref, a, (x-22, y-10, 44, 20)):
                    raise Interrupted("点击位置尚未稳定 " + rule)
                d.guard()
                if gui.GetClientRect(d.h)[2:] != d.client_size or not mouse.ready():
                    raise Interrupted("游戏被遮挡、窗口变化或用户正在操作，未点击")
                if time.monotonic()-start > .15:
                    raise Interrupted("复核帧已过期")
                mouse.submitted = True
                try:
                    if rule.startswith("ep_") and scroll is None:
                        from episode import tap
                        tap(self, mouse, rule, a, xy, client_xy, extra, animated)
                    elif scroll is not None:
                        import win32api
                        import win32con
                        if gui.GetForegroundWindow() != d.h:
                            gui.SetForegroundWindow(d.h)
                        win32api.SetCursorPos(mouse.point)
                        time.sleep(.09)
                        if (gui.GetForegroundWindow() != d.h or gui.GetCursorPos() != mouse.point
                                or not over_window(d.h, mouse.point)):
                            raise Stop("滚动位置发生变化")
                        # MaaFW 5.10.1 LegacyEvent moves to (-1,-1) for post_scroll.
                        win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, scroll, 0)
                    elif extra and not effect and rule.startswith(
                            ("goods goods_x", "tr_map_", "ev_story_back ", "ev_store ")):
                        # Let the scroll view see the pointer before pressing,
                        # so it does not interpret the initial move as a drag.
                        import win32api
                        win32api.SetCursorPos(mouse.point)
                        time.sleep(.09)
                        latest = d.capture()
                        changed = [box for box in extra if not stable(ref, latest, box)]
                        if (changed and rule.startswith("goods goods_x") and len(extra) == 4
                                and all(box in extra[-2:] for box in changed) and not self.overlay(latest)
                                and self.has(latest, rule)):
                            # Hover animates the buy button and count badge. Require the
                            # same labels, then verify the hovered frame is stable.
                            from stone import NAME, _verify
                            _verify(self, latest, zip(extra, (NAME, "無料", "購入", "1/1")))
                            hovered = d.capture()
                            changed = [box for box in extra if not stable(latest, hovered, box)]
                            latest = hovered
                        if (self.overlay(latest) or not self.has(latest, rule)
                                or changed
                                or gui.GetForegroundWindow() != d.h or gui.GetCursorPos() != mouse.point
                                or not over_window(d.h, mouse.point)
                                or gui.ClientToScreen(d.h, client_xy) != mouse.point):
                            log("tap_recheck", changed=changed,
                                focused=gui.GetForegroundWindow() == d.h, cursor=gui.GetCursorPos() == mouse.point,
                                visible=over_window(d.h, mouse.point))
                            raise Interrupted("Pointer or page changed before tap")
                        check_cancel()
                        check_job(d.ctrl.post_click(*client_xy))
                    else:
                        check_job(d.ctrl.post_click(*client_xy))
                except MaaJobFailed as exc:
                    raise Stalled("点击未收到回执") from exc
                log("sent", rule=rule, xy=xy, effect=effect)
            finally:
                if effect and not mouse.submitted:
                    self.progress.resolve(effect, "unsent", retry=True)

    def nav(self, source, xy, *dest, timeout=35, **guards):
        """Only idempotent navigation may be retried while still on the same page."""
        for attempt in range(2):
            rule, a = self.wait(*dest, source)
            if rule != source:
                return rule, a
            self.send(source, a, xy, **guards)
            try:
                return self.wait(*dest, timeout=timeout)
            except WaitExpired:
                if attempt or not self.has(self.device.capture(), source):
                    raise
                log("retry_navigation", rule=source)

    def ack(self, outcome):
        effect = self.progress.effect
        self.progress.resolve(effect, outcome)
        log("verified", effect=effect, outcome=outcome)
