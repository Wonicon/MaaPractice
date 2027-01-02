"""A single crash-consistent journal for a queue and its current UI task."""
import json
import os
from pathlib import Path
import time

from device import OUT

STEPS = ("mail", "dig", "packs", "free_ten", "activity", "drills", "maze", "circle", "circle_weekly", "simulation", "event", "mission", "seven_days")


def atomic_json(path, data):
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


class Progress:
    def __init__(self, folder=OUT, steps=STEPS):
        self.steps = tuple(steps)
        self.path = Path(folder) / "checkpoint.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data = self.initial([])
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8-sig"))
            self.data = self.initial(saved) if isinstance(saved, list) else saved
        if (self.data.get("version") != 2 or not isinstance(self.queue, list)
                or any(s not in self.steps for s in self.queue)):
            raise ValueError("不支持的检查点")
        old = self.path.with_name("pending.json")
        if old.exists():
            if self.pending is None and self.queue:
                # Upgrade pre-journal runs. No session ID means a restart is required.
                self.data["pending"] = json.loads(old.read_text(encoding="utf8"))
                self.save()
            if not self.queue or self.pending != json.loads(old.read_text(encoding="utf8")):
                raise RuntimeError("旧版 pending.json 和检查点不一致，已停止")
            old.replace(old.with_suffix(".migrated"))
        if self.pending and not self.queue:
            raise ValueError("缺少待核实操作所对应的任务")

    @staticmethod
    def initial(queue):
        return dict(version=2, queue=queue, completed=[], verified={}, pending=None,
                    last_ui=None, restarts=0)

    @property
    def queue(self):
        return self.data["queue"]

    @property
    def pending(self):
        return self.data["pending"]

    @property
    def effect(self):
        return self.pending["effect"] if self.pending else None

    def save(self):
        self.data["updated"] = time.time()
        atomic_json(self.path, self.data)

    def prepare(self, command, daily_steps, close_game):
        if command == "daily" or command in self.steps:
            daily = command == "daily"
            self.start(daily_steps if daily else [command],
                       close_game=daily if close_game is None else close_game)
        elif command in ("resume", "restart") and self.queue and close_game is not None:
            self.data["close_game"] = close_game
            self.save()

    def start(self, queue, *, close_game=False):
        if self.pending:
            raise RuntimeError("有待核实操作，请使用 resume")
        queue = list(queue)
        if any(s not in self.steps for s in queue):
            raise ValueError("队列包含当前游戏不支持的任务")
        if self.queue:
            atomic_json(self.path.with_name("previous.json"), self.data)
        self.data = self.initial(queue)
        self.data["close_game"] = close_game
        self.save()

    def done(self, effect):
        return effect in self.data["verified"]

    def record(self, name, value):
        """Store an observation separately from any pending submission."""
        self.data.setdefault("observations", {})[name] = value
        self.save()

    def mark(self, rule, effect, session):
        if effect:
            if not self.queue or self.pending or self.done(effect):
                raise RuntimeError("存在未完成提交或该操作已确认，拒绝重复提交")
            self.data["pending"] = dict(effect=effect, rule=rule, time=time.time(),
                                        session=session)
        self.data["last_ui"] = rule
        self.save()

    def resolve(self, effect, outcome, *, retry=False):
        if not effect or self.effect != effect:
            raise RuntimeError("操作与进度记录不一致")
        if not retry:
            self.data["verified"][effect] = outcome
        self.data["pending"] = None
        self.save()

    def finish(self):
        if self.pending:
            raise RuntimeError("仍有待核实操作，不得完成当前任务")
        self.data["completed"].append(dict(step=self.queue.pop(0),
                                           verified=self.data["verified"],
                                           observations=self.data.pop("observations", {})))
        self.data.update(verified={}, last_ui="home")
        self.save()
