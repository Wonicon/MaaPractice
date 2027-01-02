"""New Year story event. Local state is independent of the daily journal."""
from datetime import date, datetime, timedelta
import json
import re
import time
import unicodedata

from device import OUT
from free_ten import JST
from progress import atomic_json
from runner import Stop, log
import story

EVENT = "募る想いに酔いしれて"
END = datetime(2027, 1, 12, 4, tzinfo=JST)
PATH = OUT / "event_state.json"
HOME = "gift mission"
BANNER = HOME + " ev_open ev_ny"
HUB = "event_header ev_logo ev_missions"
PERIOD = (311, 459, 310, 36)
PANEL = "missions ev_tab"
SLOTS = ("challenge", "second", "challenge_2")


def game_day(now):
    return (now.astimezone(JST) - timedelta(hours=4)).date()


def unlock(label):
    match = re.fullmatch(r"(\d{4}/\d\d/\d\d)開催予定", unicodedata.normalize("NFKC", label))
    if match:
        return datetime.strptime(match[1], "%Y/%m/%d").date().isoformat()


def load(path=PATH):
    if path.exists():
        data = json.loads(path.read_text(encoding="utf8"))
        if data.get("event") == EVENT and data.get("end") == END.isoformat():
            return data
    return dict(event=EVENT, end=END.isoformat(), completed=[], unlocks={})


def save(data, path=PATH, now=None):
    now = now or datetime.now(JST)
    data["updated"] = now.isoformat(timespec="seconds")
    data["next_unlock"] = min((day for day in data["unlocks"].values()
                               if day > game_day(now).isoformat()), default=None)
    atomic_json(path, data)


def due(data, now):
    if now >= END:
        return False
    if not data.get("batch_clear"):
        return True
    day = data.get("next_unlock")
    return bool(day and game_day(now) >= date.fromisoformat(day))


def open_hub(r):
    _, a = r.nav(BANNER, (1166, 502), HUB, timeout=40)
    if r.v.read(a, PERIOD, line=True) != "2027/01/1203:59まで":
        raise Stop("活动期限不一致")
    return a


def read_lock(v, a, y):
    # Split at the space: the lock graphic is sometimes read as a leading '1'.
    text = v.read(a, (893, y+3, 163, 39), line=True)
    suffix = v.read(a, (1060, y+3, 104, 39), line=True)
    return unlock(text + suffix)


def schedule(r, data, a):
    r.send(HUB, a, (1018, 505), swipe=(1018, 148, 600))
    time.sleep(1.4)
    _, bottom = r.wait(HUB)
    for label, y in zip(SLOTS, (203, 354, 504)):
        day = read_lock(r.v, bottom, y)
        if day:
            data["unlocks"][label] = day
    if not set(SLOTS).issubset(data["unlocks"]):
        for label, y in zip(SLOTS, (318, 468)):
            day = read_lock(r.v, a, y)
            if day:
                data["unlocks"][label] = day
    save(data)
    log("event_schedule", unlocks=data["unlocks"], next_unlock=data["next_unlock"])


def collect(r):
    # Batch claim can reveal a second already-complete tier with its own
    # enabled button. Re-read it only after dismissing the actual receipt.
    for _ in range(30):
        time.sleep(.8)
        rule, a = r.wait(PANEL+" claim", PANEL+" claimed", story.REWARD, PANEL+" mission_clear")
        if rule.endswith("mission_clear"):
            if re.fullmatch(r"イベントミッションをクリアしました[！!ノ]?",
                            r.v.read(a, (458, 476, 514, 47), line=True)):
                return None
            raise Stop("活动全清文字无法确认")
        if rule == story.REWARD:
            r.send(rule, a, (640, 649))
        elif rule.endswith("claimed"):
            r.words(a, PANEL+" claim")
            return a
        else:
            r.send(rule, a, (1149, 664))
            r.wait(story.REWARD, timeout=35)
    raise Stop("活动领奖次数超限")


def rows(a):
    from circle_tasks import spans
    area = a[119:617]
    tops = [119+y for y, end in spans(area[:, 756:764].min(axis=2).mean(axis=1) > 219)
            if 108 <= end-y <= 115]
    rail = area[:, 1244:1257]
    thumb = spans(((rail[:, :, 0] > 210) & (rail[:, :, 2] < 80)).sum(axis=1) > 2)
    if not tops or len(thumb) > 1:
        raise Stop("活动任务列表未就绪")
    if not thumb:
        return tops, 0, len(tops), True
    start, end = thumb[0]
    scale = len(area)/(end-start)
    total = round((len(area)*scale+7)/119)
    first = round((start*scale + tops[0]-119)/119)
    return tops, first, total, end >= len(area)-2


def read_task(v, a, y):
    title = v.read(a, (179, y+6, 574, 39), line=True)
    if not title:
        title = v.read(a, (184, y+6, 565, 39), line=True, threshold=.72)
    fraction = v.read(a, (479, y+73, 85, 33), line=True)
    if not re.fullmatch(r"\d+/\d+", fraction):
        fraction = v.read(a, (482, y+75, 64, 29), line=True)
    # At low contrast OCR sometimes reads the dakuten in ベ as a handakuten.
    title = unicodedata.normalize("NFKC", title).replace("イペント期間中", "イベント期間中")
    return dict(title=title, progress=fraction,
                button=v.read(a, (1100, y+37, 78, 37), line=True))


def scan(r):
    found = {}
    for _ in range(8):
        _, a = r.wait(PANEL+" claimed")
        tops, first, total, bottom = rows(a)
        for index, y in enumerate(tops, first):
            if index not in found:
                found[index] = read_task(r.v, a, y)
        if bottom and set(found) == set(range(total)):
            return [found[i] for i in range(total)]
        begin, end = (205, 501) if bottom else (501, 205)
        r.send(PANEL, a, (805, begin), swipe=(805, end, 500))
        time.sleep(1.3)
    raise Stop("活动任务列表未读完")


def maze_count(row):
    title = re.fullmatch(r"イベント期間中にメイズ探索を([0-9]{1,2})回行う", row["title"])
    count = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})", row["progress"])
    if title and count and title[1] == count[2] and row["button"] == "挑戦":
        current, goal = int(count[1]), int(count[2])
        if current < goal:
            return current, goal


class MazeCard:
    def __init__(self, expected):
        self.expected = expected

    def challenge(self, r, kind):
        for _ in range(3):
            time.sleep(.35)
            _, a = r.wait(PANEL+" claimed")
            for y in rows(a)[0]:
                if maze_count(read_task(r.v, a, y)) == self.expected:
                    r.send(PANEL+" claimed", a, (1140, y+55),
                           extra=[(180, y+6, 574, 39), (479, y+73, 85, 33), (1100, y+37, 78, 37)])
                    return
        raise Stop("无法复核活动迷宫任务，未出击")


def mark(data, key):
    if key not in data["completed"]:
        data["completed"].append(key)
    save(data)


def summarize(data, tasks, now):
    data["remaining"] = tasks
    data["checked_day"] = game_day(now).isoformat()
    data["batch_clear"] = True
    data["unlocks"].pop("login", None)
    for row in tasks:
        title = row["title"]
        if "ログイン" in title:
            count = re.fullmatch(r"(\d{1,2})/(\d{1,2})", row.get("progress", ""))
            days = max(1, int(count[2])-int(count[1])) if count else 1
            data["unlocks"]["login"] = (game_day(now) + timedelta(days=days)).isoformat()
        elif re.search(r"チ[ャヤ]レンジ", title):
            if data["unlocks"].get("challenge", "") <= data["checked_day"]:
                data["batch_clear"] = False
        elif "HARD1-" in title:
            if data["unlocks"].get("hard1", "") <= data["checked_day"]:
                data["batch_clear"] = False
        elif re.search(r"(?:NORMAL|HARD)2-", title):
            slot = "hard2" if "HARD2-" in title and "hard2" in data["unlocks"] else "second"
            if data["unlocks"].get(slot, "") <= data["checked_day"]:
                data["batch_clear"] = False
        else:
            data["batch_clear"] = False
    data["all_clear"] = not tasks and not any(day > data["checked_day"] for day in data["unlocks"].values())
    save(data, now=now)


def open_tasks(r, data):
    a = open_hub(r)
    schedule(r, data, a)
    r.nav(HUB, (448, 567), PANEL)
    time.sleep(1)


def complete(r):
    data = load()
    p = r.progress
    now = datetime.now(JST)
    if not p.pending and not due(data, now):
        p.record("event", "expired" if now >= END else data.get("next_unlock") or "complete")
        return
    data["batch_clear"] = False
    save(data)
    open_tasks(r, data)
    for _ in range(35):
        if (p.effect or "").startswith("maze:"):
            current = int(p.effect.split(":")[1])
            verify_maze(r, current, data)
        tasks = [] if collect(r) is None else scan(r)
        log("event_tasks", tasks=tasks)
        data["remaining"] = tasks
        save(data)
        if advance(r, data, tasks):
            continue
        summarize(data, tasks, datetime.now(JST))
        p.record("event", dict(batch_clear=data["batch_clear"], next_unlock=data["next_unlock"],
                               remaining=tasks))
        log("event_status", batch_clear=data["batch_clear"], next_unlock=data["next_unlock"],
            remaining=tasks)
        r.home(PANEL)
        return
    raise Stop("活动步骤达到上限，请核实进度")


def verify_maze(r, current, data):
    p = r.progress
    goal = p.data["observations"]["event_maze_goal"]
    for _ in range(3):
        time.sleep(.6)
        _, a = r.wait(PANEL+" claimed", PANEL+" claim")
        for y in rows(a)[0]:
            row = read_task(r.v, a, y)
            if row["title"] != f"イベント期間中にメイズ探索を{goal}回行う":
                continue
            if row["progress"] == f"{current+1}/{goal}":
                r.ack(row["progress"])
                data["maze"] = current+1
                if current+1 == goal:
                    mark(data, f"maze:{goal}")
                else:
                    save(data)
                return
    raise Stop("活动迷宫任务无法确认进度，未再次出击")


def advance(r, data, tasks):
    import maze
    for row in tasks:
        match = re.search(r"(NORMAL|HARD)([12])-[1-9][0-9]?", row["title"])
        if match and row["button"] == "挑戦" and match[1]+match[2] not in data["completed"]:
            difficulty, chapter = match.groups()
            release = "hard"+chapter if difficulty == "HARD" else "second" if chapter == "2" else None
            if release and data["unlocks"].get(release, "") > game_day(datetime.now(JST)).isoformat():
                continue
            _, a = r.wait(PANEL+" claimed")
            for y in rows(a)[0]:
                visible = read_task(r.v, a, y)
                if re.search(re.escape(match[0])+r"(?!\d)", visible["title"]) and visible["button"] == "挑戦":
                    r.send(PANEL+" claimed", a, (1140, y+55),
                           extra=[(179, y+6, 574, 39), (1100, y+37, 78, 37)])
                    page, frame = r.wait(story.BATTLE, story.PLAY, story.CLEAR)
                    if difficulty == "HARD" and page == story.CLEAR and r.has(frame, "ev_locked"):
                        check_hard_lock(r, data, chapter)
                        r.home(story.CLEAR+" house")
                        open_tasks(r, data)
                        if data["unlocks"].get(release, "") <= game_day(datetime.now(JST)).isoformat():
                            raise Stop("活动困难关仍锁定，解锁时间未确认")
                        return True
                    run_story(r, data, difficulty, chapter)
                    return True
    for row in tasks:
        count = maze_count(row)
        if count:
            current, goal = count
            if (current < data.get("maze", 0) or r.progress.done(f"maze:{current}")
                    or f"maze:{goal}" in data["completed"]):
                raise Stop("活动迷宫进度回退，未再次出击")
            r.progress.record("event_maze_goal", goal)
            maze.enter(r, MazeCard(count), current, PANEL)
            verify_maze(r, current, data)
            return True
    return False


def run_story(r, data, difficulty, chapter):
    key = difficulty + chapter
    def checkpoint(stage):
        index = int(stage.split("-")[1])
        stages = data.setdefault("stages", {})
        if index < stages.get(key, 0):
            raise Stop("活动关卡编号回退，禁止重复挑战")
        stages[key] = index
        save(data)
    story.run(r, chapter=chapter, on_stage=checkpoint)
    mark(data, key)
    if difficulty == "NORMAL":
        check_hard_lock(r, data, chapter)
    r.home(story.CLEAR+" house")
    open_tasks(r, data)


def check_hard_lock(r, data, chapter):
    _, a = r.wait(story.CLEAR)
    if not r.has(a, "ev_locked"):
        return
    r.send(story.CLEAR+" ev_locked", a, (1176, 551))
    time.sleep(.35)
    toast = r.v.read(r.device.capture(), (408, 337, 474, 45), line=True)
    m = re.fullmatch(r"(\d{4}/\d\d/\d\d)04:00に解放されます", toast)
    if m:
        data["unlocks"]["hard"+chapter] = datetime.strptime(m[1], "%Y/%m/%d").date().isoformat()
        save(data)
    time.sleep(1.5)
