"""Offline integration test with local raw PNGs. No Win32 input controller."""
from pathlib import Path

import cv2
from maa.controller import CustomController
from maa.define import LoggingLevelEnum
from maa.pipeline import JAnd
from maa.tasker import Tasker

from device import OUT, check_job
from vision import Vision

GET = "MGG MAZE RELIC GET"
BUS = "MGG MAZE 前总线"


class Replay(CustomController):
    def __init__(self):
        super().__init__()
        self.clicks = []

    def connect(self):
        return True

    def get_features(self):
        return 0

    def request_uuid(self):
        return "offline"

    def screencap(self):
        return self.before if len(self.clicks) < 2 else self.after

    def click(self, x, y):
        self.clicks.append((x, y))
        return True

    def reject(self, *args):
        return False

    start_app = stop_app = swipe = touch_down = touch_move = touch_up = reject
    click_key = input_text = key_down = key_up = reject


def replay(folder=OUT):
    Tasker.set_stdout_level(LoggingLevelEnum.Error)
    d = Replay()
    d.before = cv2.imread(str(folder / "relic_get.png"))
    d.after = cv2.imread(str(folder / "event_next.png"))
    if d.before is None or d.after is None:
        raise FileNotFoundError("need relic_get.png and event_next.png")
    check_job(d.post_connection())
    v = Vision(type("Offline", (), {"ctrl": d}))
    t = v.tasker
    negatives = 0
    for p in sorted(folder.glob("*.png")):
        if p.stem == "relic_get":
            continue
        a = cv2.imread(str(p))
        if a.shape[:2] != (720, 1280):
            continue
        j = t.post_recognition("And", JAnd(all_of=[GET]), a).wait()
        assert not j.get().nodes[0].recognition.hit, p
        negatives += 1
        t.clear_cache()
    print("negative frames", negatives)
    result = check_job(t.post_task(BUS, {
        BUS: {"timeout": 2000},
        GET: {"max_hit": 3},
        "MGG 继续": {"next": []}
    }), timeout=15).get()
    nodes = [n.name for n in result.nodes]
    print(nodes, d.clicks)
    assert nodes == [BUS, GET, BUS, GET, BUS, "MGG 继续"]
    assert len(d.clicks) == 3
    assert all(1233 <= x < 1239 and 40 <= y < 46 for x, y in d.clicks[:2])
    x, y = d.clicks[2]
    assert 1030 < x < 1270 and 606 <= y < 712


if __name__ == "__main__":
    replay()
