"""Bounded screen transitions. Only navigation may be repeated automatically."""
import json
import re
import time

import cv2

from device import OUT, SIZE, MaaJobFailed, Stalled, check_job, gui
from legacy import legacy_input
from lifecycle import check_cancel
from progress import Progress
from vision import Vision, crop


class Stop(RuntimeError):
    pass


class Unsent(Stop):
    pass


class WaitExpired(Stop):
    pass


class Disconnected(Stop):
    pass


NETWORK = "network to_title"
PREVIOUS_RANK = "rank_result overlay_x previous_rank"
LOADING = (515, 570, 251, 44)


def loading_hint(image):
    b, g, r = cv2.split(crop(image, LOADING).astype("int16"))
    cyan = (b > 175) & (g > 155) & (b-r > 60) & (g-r > 50)
    if cyan.sum() <= 1300:
        return False
    white = (b > 215) & (g > 215) & (r > 215)
    # LOADING covers the entire strip with white letters and a cyan outline.
    # A solid cyan movie frame should not trigger OCR on the final frame.
    return all(cyan[:, i:i+35].sum() > 75 and white[:, i:i+35].sum() > 65
               for i in range(0, 245, 35))


# Keep OCR outside the final capture-to-input interval. Its ROI must still
# match the very frame that was read when we dispatch the click.
WORDS = {
    "quick_button": ((756,546,102,38), "時短受取"),
    "quick_prompt": ((395,150,491,31), "ジ[ェエ]ムを使用して時短受取を実行しますか[？?]"),
    "quick_submit": ((720,629,80,40), "実行"),
    "network": ((464, 344, 356, 47), "通信中にエラーが発生しました"),
    "to_title": ((551, 527, 179, 38), "タイトルに戻る"),
    "title": ((9, 682, 144, 28), r"ID[:：]タッ?[プブ]で表示"),
    "notice": ((570, 39, 143, 41), "お知らせ"),
    "mail": ((104, 13, 190, 40), "プレゼントBOX"),
    "world_btn": ((14, 331, 136, 43), "ワールド共有"),
    "shared": ((14, 331, 136, 43), "ワールド共有"),
    "empty": ((518, 439, 407, 44), "受取可能なプレゼントがありません"),
    "gift": ((1175, 171, 96, 28), "プレゼント"),
    "mission": ((1166, 244, 111, 32), "ミッション"),
    "quest_btn": ((717, 664, 105, 39), "クエスト"),
    "quest": ((104, 13, 116, 41), "クエスト"),
    "dig": ((601, 39, 76, 41), "採掘"),
    "collect": ((921, 546, 77, 36), "受取"),
    "level": ((456, 209, 370, 58), "LEVELUP"),
    "received": ((490, 140, 304, 43), "以下の報酬を獲得しました"),
    "shop": ((104, 13, 117, 43), "ショップ"),
    "pack_on": ((12, 258, 124, 39), "お得[パバ]ック"),
    "daily": ((206, 108, 186, 39), "・?デイリー・?"),
    "weekly": ((494, 108, 166, 38), "・?ウィークリー・?"),
    "monthly": ((765, 108, 178, 38), "・?マンスリー・?"),
    "free_card": ((304, 438, 96, 44), "無料"),
    "buy": ((540, 39, 201, 44), "商品購入"),
    "buy_btn": ((709, 628, 96, 38), "購入"),
    "bought": ((535, 39, 205, 42), "購入完了"),
    "items": ((480, 142, 319, 38), "以下のアイテムを獲得しました"),
    "activity_btn": ((1025, 578, 119, 39), "課外活動"),
    "activity": ((559, 41, 166, 40), "課外活動"),
    "take": ((798, 631, 163, 35), "一括受取"),
    "dispatch": ((562, 633, 157, 35), "一括活動"),
    "dispatch_check": ((529, 39, 225, 42), "課外一括活動"),
    "battle": ((714, 145, 103, 34), "戦術演習"),
    "attack": ((1118, 656, 92, 39), "出[撃擊]"),
    "prepare": ((1100, 568, 129, 40), "出[撃擊]準備"),
    "score": ((440, 174, 166, 44), "ダメージ集計"),
    "next": ((1102, 643, 103, 47), "次へ"),
    "exercise": ((104, 13, 110, 42), "戦術演習"),
    "previous_rank": ((304, 278, 379, 61), "前回ランク確定"),
    "exercise_btn": ((946, 446, 134, 33), "戦術演習"),
    "circle_btn": ((490, 669, 115, 29), "サークル"),
    "circle": ((103, 13, 112, 42), "サークル"),
    "circle_mission": ((979, 105, 108, 34), "ミッション"),
    "circle_label": ((194, 646, 163, 36), "サークル貢献度"),
    "cd": ((0, 300, 139, 35), "デイリー"),
    "cw": ((1, 383, 136, 39), "ウィークリー"),
    "gacha": ((104, 13, 89, 42), "ガチ[ャヤ]"),
    "circle_gacha": ((887, 98, 381, 75), "サークルガチ[ャヤ]"),
    "sim_title": ((104, 14, 205, 40), "バトルシミ[ュユ]レート"),
    "tower_sale": ((519, 169, 236, 35), "フラッシ[ュユ]セール"),
    "sim_prepare": ((1100, 657, 126, 43), "出[撃擊]準備"),
    "ev_tab": ((34, 339, 96, 41), "イベント"),
    "ev_open": ((1076, 425, 62, 27), "開催中"),
    "ev_missions": ((405, 556, 126, 29), "ミッション"),
    "days_claim": ((1090, 647, 120, 36), "一括受取"),
    "ten_close": ((584, 611, 112, 40), "閉じる"),
    "ten_top": ((1075, 658, 171, 38), "ガチ[ャヤ]TOPへ"),
    "ten_button": ((1147, 542, 111, 35), "10回募集"),
    "ten_zero": ((1146, 580, 36, 27), "0"),
    "draw_one": ((875, 540, 148, 40), "1回募集"),
    "draw_ticket": ((900, 578, 99, 34), "1"),
    "short_confirm": ((598, 141, 84, 45), "確認"),
    "draw_confirm": ((435, 306, 414, 38), "サークルガチ[ャヤ]を1回募集しますか[？?]"),
    "draw_submit": ((716, 528, 87, 37), "募集"),
    "draw_team": ((600, 191, 470, 60), "どのチームを指揮しますか[？?]"),
    "draw_skip": ((1133, 26, 81, 36), "SKIP"),
    "draw_result": ((500, 92, 280, 70), "RESULT"),
    "draw_top": ((830, 657, 193, 41), "ガチ[ャヤ]TOPへ"),
    "exchange": ((107, 16, 79, 36), "交[換换]所"),
    "circle_tab": ((23, 299, 121, 34), "サークル"),
    "ticket_offer": ((184, 178, 187, 39), "サークルガチ[ャヤ]チケット"),
    "ticket_bar": ((335, 401, 42, 41), "5"),
    "trade_check": ((562, 39, 154, 44), "交[換换]確認"),
    "trade_ticket": ((431, 178, 293, 42), "サークルガチ[ャヤ]チケット"),
    "trade_one": ((614, 558, 52, 38), "1"),
    "trade_submit": ((715, 630, 88, 40), "交[換换]"),
    "maze": ((104, 13, 134, 42), "メイズ探索"),
    "maze_start": ((1082, 566, 136, 45), "探索準備"),
    "maze_team": ((1111, 659, 101, 39), "探索"),
    "maze_formation": ((104, 13, 151, 42), "クエスト準備"),
    "maze_relic_header": ((13, 19, 89, 40), "進行度"),
    "relic_choice": ((510, 3, 258, 53), "レリック選択"),
    "route": ((526, 4, 214, 53), "ルート選択"),
    "route_btn": ((1090, 650, 134, 39), "ルート選[択折]"),
    "report": ((283, 648, 149, 39), "戦闘レポート"),
    "event_next": ((1102, 643, 103, 47), "次へ"),
    "maze_result": ((427, 21, 431, 66), "SEARCHRESULTS"),
    "maze_result_next": ((1094, 643, 123, 43), "次へ"),
    "tune": ((104, 13, 173, 42), "チューンナップ"),
    "tune_done": ((1110, 647, 89, 39), "完了"),
    "tune_max": ((1144, 110, 74, 34), "MAX"),
    "tune_s1": ((184, 108, 120, 31), "スキルレポート[ⅠI1]?"),
    "tune_s2": ((329, 107, 136, 34), "スキルレポート(?:Ⅱ|II|2|リ)?"),
    "tune_d_btn": ((495, 107, 121, 34), "ディスク"),
    "tune_u_btn": ((650, 107, 109, 34), "ユニット"),
    "tune_d": ((312, 160, 223, 41), "アップデートディスク"),
    "tune_u": ((312, 160, 223, 41), "アップデートユニット"),
    "tune_buy": ((526, 202, 132, 35), "最大購入"),
    "art_physical": ((164, 105, 157, 38), "物理タイプ"),
    "art_attack": ((829, 164, 276, 35), "アーティファクト【攻[撃擊][力カ]】"),
    "art_insert": ((1053, 198, 125, 41), "投入"),
    "art_upgrade": ((1045, 203, 147, 33), "最大強化"),
    "maze_leave": ((1080, 647, 135, 44), "立ち去る"),
    "explore_status": ((903, 649, 109, 37), "探索状[況况]"),
    "missions": ((103, 13, 132, 42), "ミッション"),
    "md": ((7, 255, 140, 34), "デイリー"),
    "mw": ((5, 335, 136, 39), "ウィークリー"),
    "claim": ((1081, 643, 144, 41), "一括受取"),
    "weekly_clear": ((458, 476, 514, 47), "ウィークリーミッションをクリアしました[！!ノ]?"),
    "mission_clear": ((484, 477, 463, 47), "デイリーミッションをクリアしました[！!ノ]?"),
    "event_relic_get": ((505, 283, 270, 44), "RELICGET"),
    "relic_get": ((462, 258, 353, 58), "RELICGET"),
}

# Recognize these prompts before borrowing the mouse. Compare the actual
# glyphs on the last frame, ignoring the moving background behind them.
ANIMATED_TEXT = {"draw_team", "previous_rank"}

# On some rendering setups the small outlined labels lose a glyph in OCR.
# These alternatives apply only with the original independent image anchors.
NAVIGATION_WORDS = {
    "title": r"I?D[:：][タ9][ッツ]?[プブ]で表示",
    "gift": r"プ?レゼント",
}


def log(event, **fields):
    line = json.dumps(dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), event=event, **fields),
                      ensure_ascii=False)
    print(line, flush=True)
    with (OUT / "events.jsonl").open("a", encoding="utf8") as f:
        print(line, file=f)


def stable(old, new, rect):
    return cv2.absdiff(crop(old, rect), crop(new, rect)).mean() < 6


def same_letters(old, new, rect):
    def ink(a):
        return cv2.inRange(crop(a, rect), (225, 225, 225), (255, 255, 255))
    a, b = ink(old), ink(new)
    return (100 < cv2.countNonZero(a) < a.size*.6 and
            cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0] > .87)


class Runner:
    def __init__(self, device, progress=None):
        self.device = device
        self.v = Vision(device)
        self.progress = progress or Progress()

    def has(self, a, rule):
        for name in rule.split():
            if name in ANIMATED_TEXT:
                roi, pattern = WORDS[name]
                if not re.fullmatch(pattern, self.v.read(a, roi, line=True)):
                    return False
            elif not self.v.match(a, name):
                return False
        return True

    def words(self, a, rule):
        """Check semantic invariants on the same frame as the button state."""
        rects = []
        home_controls = {"gift", "mission", "circle_btn", "quest_btn", "shop_btn"}
        for key in rule.split():
            if key in WORDS:
                roi, pattern = WORDS[key]
                if key == "mission_clear" and {"cw", "mw"}.intersection(rule.split()):
                    # The weekly message extends beyond both ends of the daily label.
                    roi, pattern = WORDS["weekly_clear"]
                if not self.word_matches(a, key, roi, pattern):
                    if (key not in home_controls or
                            not {"gift", "mission"}.issubset(rule.split()) or
                            not self.has(a, "gift mission circle_btn quest_btn shop_btn")):
                        raise Unsent("OCR 未通过 " + key)
                    log("control_fallback", anchor=key, page="home")
                    rects.extend(self.v.anchors[name][0] for name in sorted(home_controls))
                    continue
                if key != "title" and key not in ANIMATED_TEXT:
                    rects.append(roi)
        return rects

    def word_matches(self, image, key, roi, pattern):
        observed = self.v.read(image, roi, line=True)
        if re.fullmatch(pattern, observed):
            return True
        # A second OCR pass is only accepted with a matching page anchor and
        # a complete expected label (or an observed navigation-only variant).
        if key in ANIMATED_TEXT or not self.v.match(image, key):
            return False
        if key == "title" and self.title_world(image):
            log("control_fallback", anchor="title", page="title", control="world_label")
            return True
        alternative = NAVIGATION_WORDS.get(key, pattern)
        if re.fullmatch(alternative, self.v.read(image, roi, line=True, threshold=.70)):
            log("ocr_fallback", anchor=key)
            return True
        x, y, w, h = roi
        for pad in (2, 5):
            left, top = max(0, x-pad), max(0, y-pad)
            expanded = (left, top, min(SIZE[0], x+w+pad)-left,
                        min(SIZE[1], y+h+pad)-top)
            if re.fullmatch(alternative, self.v.read(image, expanded, line=True)):
                log("ocr_fallback", anchor=key, padding=pad)
                return True
        log("ocr_rejected", anchor=key, observed=observed)
        return False

    def title_world(self, image):
        world = self.v.read(image, (571, 535, 146, 36), line=True)
        return bool(re.fullmatch(r"ワールド\d+-\d+", world) or (
            self.v.match(image, "title") and re.fullmatch(r"フールド\d+-\d+", world)))

    def integer(self, image, *boxes):
        """Use padding variants for narrow numerals, never assume missing = 0."""
        values = set()
        for box in boxes:
            s = self.v.read(image, box, line=True)
            if re.fullmatch(r"0|[1-9][0-9]{0,3}", s):
                values.add(int(s))
        if len(values) != 1:
            raise Stop(f"数值不明确 {boxes} {values}")
        return values.pop()

    def wait(self, *rules, timeout=25, leaving_network=False):
        deadline = time.monotonic() + timeout
        delay = .1
        extended = False
        while True:
            check_cancel()
            a = self.device.capture()
            if self.has(a, NETWORK) and NETWORK not in rules:
                if not leaving_network:
                    raise Disconnected("通信异常")
            elif "report next" in rules and self.has(a, "tower_sale overlay_x"):
                # A milestone sale may cover the tower victory screen.
                self.send("tower_sale overlay_x", a, (1236, 43), animated=True)
                time.sleep(.7)
            elif self.has(a, "aff_up aff_label"):
                self.send("aff_up aff_label", a, (638, 290))
                time.sleep(.7)
            elif self.has(a, "level_popup level_rank"):
                self.send("level_popup level_rank", a, (633, 272))
                time.sleep(.7)
            elif "level rank" not in rules and self.has(a, "level rank"):
                self.send("level rank", a, (632, 230))
                time.sleep(.7)
            elif loading_hint(a) and "LOADING" in self.v.read(a, LOADING, line=True):
                if not extended:
                    extended = True
                    deadline = max(deadline, time.monotonic()+90)
                    log("loading")
            else:
                for rule in rules:
                    if self.has(a, rule):
                        return rule, a
            if time.monotonic() >= deadline:
                cv2.imwrite(str(OUT / "timeout.png"), a)
                raise WaitExpired(f"等待超时 {rules}，已保存 timeout.png")
            time.sleep(delay)
            delay = min(.8, delay * 1.25)

    def send(self, rule, ref, xy, *, extra=(), effect=None, animated=False, swipe=None):
        # A newly opened dialog can already match its anchors half way through
        # a fade. Unsent is raised only *before* submitting an input to Maa.
        # Never rebase a caller's price, item or count onto a different value.
        original = ref
        for attempt in range(3):
            try:
                return self._send_once(rule, ref, xy, extra, effect, animated, swipe)
            except Unsent as exc:
                if attempt == 2 or (effect and self.progress.pending):
                    raise
                time.sleep(.3)
                ref = self.device.capture()
                if self.has(ref, NETWORK) and rule != NETWORK:
                    raise Disconnected("复核时发生通信异常") from exc
                # A daily mission toast briefly covers the mining title after
                # collecting. Wait for it to clear, retaining the original price.
                if (rule == "dig close quick_button" and not self.has(ref, "dig")
                        and self.has(ref, "close quick_button")):
                    _, ref = self.wait(rule, timeout=8)
                if not self.has(ref, rule) or not all(stable(original, ref, r) for r in extra):
                    raise
                log("recheck", rule=rule, reason=str(exc), attempt=attempt+2)

    def _send_once(self, rule, ref, xy, extra, effect, animated, swipe):
        x, y = xy
        d = self.device
        rects = list(extra)
        if not animated:
            rects.append((x-24, y-12, 48, 24))
        rects.extend(self.words(ref, rule))
        with legacy_input(d.h, xy, log) as mouse:
            # fsync can take hundreds of ms on Windows. Persist intent first,
            # then take the last frame and validate the pointer immediately.
            self.progress.mark(rule, effect, d.target.created)
            try:
                self.dispatch(rule, ref, mouse, rects, effect, swipe)
            finally:
                if effect and not mouse.submitted:
                    self.progress.resolve(effect, "not sent", retry=True)

    def dispatch(self, rule, ref, mouse, rects, effect, swipe=None):
        d = self.device
        x, y = mouse.xy
        start = time.monotonic()
        fresh = d.capture()
        if rule == "title":
            # The title movie changes behind the lettering. Check the world
            # label independently instead of comparing background pixels.
            if not self.title_world(fresh):
                raise Unsent("未确认服务器标志")
        if rule != NETWORK and self.has(fresh, NETWORK):
            raise Disconnected("点击前检测到通信异常")
        if loading_hint(fresh) and "LOADING" in self.v.read(fresh, LOADING, line=True):
            raise Unsent("正在加载")
        mismatched = [key for key in rule.split() if not (
            same_letters(ref, fresh, WORDS[key][0]) if key in ANIMATED_TEXT
            else self.v.match(fresh, key))]
        changed = [rect for rect in rects if not stable(ref, fresh, rect)]
        if mismatched or changed:
            log("frame_changed", rule=rule, anchors=mismatched, regions=changed)
            raise Unsent("复核帧已变化，取消点击 " + rule)
        d.guard()
        if gui.GetClientRect(d.h)[2:] != SIZE or not mouse.ready():
            raise Unsent("窗口遮挡、尺寸改变或鼠标被占用")
        if swipe:
            end = gui.ClientToScreen(d.h, swipe[:2])
            if any(gui.WindowFromPoint((round(mouse.point[0]+(end[0]-mouse.point[0])*i/10),
                                        round(mouse.point[1]+(end[1]-mouse.point[1])*i/10))) != d.h
                   for i in range(1, 11)):
                raise Unsent("滚动路径被遮挡")
        latency = (time.monotonic()-start)*1000
        if latency > 150:
            raise Unsent(f"复核耗时过长 {latency:.0f}ms")
        if not mouse.ready():
            raise Unsent("提交前窗口或光标发生变化")
        mouse.submitted = True
        try:
            if swipe:
                mouse.point = end
                check_job(d.ctrl.post_swipe(x, y, *swipe))
                mouse.end_swipe()
            else:
                check_job(d.ctrl.post_click(x, y))
        except MaaJobFailed as exc:
            raise Stalled("Maa 输入失败，需要核对结果") from exc
        log("sent", rule=rule, xy=mouse.xy, check_ms=round(latency, 2), effect=effect, swipe=swipe,
            cursor_moved=gui.GetCursorPos() != mouse.point)

    def ack(self, outcome):
        self.progress.resolve(self.progress.effect, outcome)
        log("verified", outcome=outcome)

    def reconcile(self, effect, applied):
        """Only a freshly loaded task page may resolve a previous submission."""
        record = self.progress.pending
        if not record or record["effect"] != effect:
            return
        if not record.get("session") or record["session"] == self.device.target.created:
            raise Stop("需在重登后核对提交结果")
        self.progress.resolve(effect, "verified on re-entry", retry=not applied)
        log("reconciled", effect=effect, applied=applied)

    def nav(self, source, xy, *dest, timeout=15, **guards):
        for attempt in range(2):
            rule, a = self.wait(*dest, source)
            if rule != source:
                return rule, a
            try:
                self.send(source, a, xy, **guards)
                return self.wait(*dest, timeout=timeout, leaving_network=source == NETWORK)
            except Unsent:
                if attempt:
                    raise
                time.sleep(.5)
            except WaitExpired:
                if attempt or not self.has(self.device.capture(), source):
                    raise
                log("navigation_retry", rule=source)

    def exercise_count(self, rule="exercise house", roi=(1068, 525, 195, 42)):
        deadline = time.monotonic() + 40
        previous = None
        while time.monotonic() < deadline:
            pages = (rule, PREVIOUS_RANK) if rule == "exercise house" else (rule,)
            page, a = self.wait(*pages, timeout=max(.1, deadline-time.monotonic()))
            if page == PREVIOUS_RANK:
                self.nav(page, (1236, 43), rule, animated=True)
                previous = None
                continue
            text = self.v.read(a, roi, line=True)
            if re.fullmatch("本日あと[0-5]回", text) and text == previous:
                return remaining(text), a
            previous = text
            time.sleep(.3)
        raise WaitExpired("演习次数未稳定")

    def exercise(self, limit):
        if not 0 <= limit <= 5:
            raise Stop("演习次数超出范围")
        count, a = self.exercise_count()
        log("remaining", count=count)
        played = 0
        pending = self.progress.effect
        if pending:
            if pending == f"exercise:{count+1}":
                self.reconcile(pending, True)
                played = 1
            elif pending == f"exercise:{count}":
                self.reconcile(pending, False)
            else:
                raise Stop("演习余次与检查点不符")
        while count and played < limit:
            if self.progress.done(f"exercise:{count}"):
                raise Stop("演习余次已扣除，禁止重复出击")
            page = "exercise prepare"
            if not self.has(a, page):
                # The remaining count settles before the button lights up.
                self.wait(page, timeout=12)
            rule, _ = self.nav(page, (1163, 588), "battle attack",
                               extra=[(1068, 525, 195, 42)])
            roi = (1078, 620, 173, 34)
            confirmed, a = self.exercise_count(rule, roi)
            if confirmed != count:
                raise Stop("演习余次不一致")
            self.send(rule, a, (1163, 679), extra=[roi], effect=f"exercise:{count}")
            self.wait("score next", timeout=180)
            self.nav("score next", (1156, 667), "exercise house", timeout=30)
            time.sleep(2)
            remaining_count, a = self.exercise_count()
            if remaining_count != count-1:
                raise Stop("未验证演习次数扣减")
            count = remaining_count
            self.ack(f"exercise:{count}")
            played += 1
            log("remaining", count=count)
        return played


def remaining(text):
    m = re.fullmatch("本日あと([0-5])回", text)
    if not m:
        raise Stop("无法核对演习余次 " + text)
    return int(m[1])
