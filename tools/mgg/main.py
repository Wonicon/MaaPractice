"""MGG CLI. Re-enter a task from the lobby after a bounded process restart."""
import argparse
from tempfile import TemporaryDirectory
import time

import cv2
import circle_weekly
import event_tasks
import maze
import free_ten
import story
import win32api
import win32event
from maa.library import Library

from daily import ACT, DRILL_CHOICE, HOME, LOGIN_BONUSES, QUEST, REWARD, Daily
from device import Device, LostGame, OUT, ROOT, Stalled
from lifecycle import check_cancel, close_completed, close_options, restart, unique
from progress import Progress, STEPS
from runner import Disconnected, NETWORK, PREVIOUS_RANK, Stop, WaitExpired, log

RECOVERABLE = (Disconnected, WaitExpired, LostGame, TimeoutError, Stalled)


def recover(r):
    """Only leave known screens. Never blindly close a dialog or abort a battle."""
    a = r.device.capture()
    if r.has(a, NETWORK):
        raise Disconnected("通信异常")
    if (r.has(a, HOME) or r.has(a, "title") or any(r.has(a, key) for key in LOGIN_BONUSES)
            or (r.progress.queue[:1] == ["mail"] and not r.progress.pending and r.has(a, REWARD))
            or (r.has(a, "overlay_x") and r.v.read(a, (296, 476, 93, 34), line=True) == "DAY1")):
        r.lobby()
        return
    if (r.progress.queue[:1] == ["dig"] and not r.progress.pending
            and r.has(a, "quick_prompt quick_submit")):
        # Cancel and recheck the zero price from the mining screen.
        r.nav("quick_prompt quick_submit", (520, 649), "dig close")
        r.nav("dig close", (640, 650), HOME)
        return
    if r.progress.queue[:1] == ["drills"] and r.has(a, DRILL_CHOICE + " overlay_x"):
        r.nav(DRILL_CHOICE + " overlay_x", (1236, 43), QUEST)
        r.home(QUEST)
        return
    if r.progress.queue[:1] == ["free_ten"] and r.has(a, free_ten.PAGE):
        free_ten.leave(r)
        return
    if (r.progress.queue and r.progress.queue[0] in ("drills", "maze", "circle", "circle_weekly")
            and not r.progress.pending and r.progress.data["last_ui"] == "circle circle_mission"
            and r.has(a, REWARD)):
        r.home(r.circle_entry_reward())
        return
    if r.progress.queue[:1] == ["event"]:
        if r.has(a, REWARD) and r.progress.data.get("last_ui") == event_tasks.PANEL+" claim":
            r.nav(REWARD, (640, 649), event_tasks.PANEL)
            r.home(event_tasks.PANEL)
            return
        for rule in (event_tasks.HUB, event_tasks.PANEL, story.PLAY, story.BATTLE, story.CLEAR):
            if r.has(a, rule):
                r.home(rule)
                return
    if r.progress.queue[:1] == ["seven_days"] and r.has(a, "days_list days_close"):
        r.nav("days_list days_close", (640, 649), HOME)
        return
    if r.progress.queue[:1] == ["seven_days"] and r.has(a, "missions days_event house"):
        r.home("missions days_event house")
        return
    if (r.progress.queue[:1] == ["simulation"] and not r.progress.pending
            and r.progress.data["last_ui"] == "sim_title sim_now sim_prepare"
            and r.has(a, "sim_prep sim_allowed attack")):
        r.nav("sim_prep sim_allowed attack", (55, 35), "sim_title sim_now")
        r.home("sim_title sim_now")
        return
    if r.progress.queue[:1] == ["simulation"] and r.has(a, "sim_title house"):
        r.home("sim_title house")
        return
    if r.has(a, PREVIOUS_RANK):
        r.nav(PREVIOUS_RANK, (1236, 43), "exercise house", animated=True)
        r.home("exercise house")
        return
    if r.has(a, ACT):
        r.nav(ACT, (402, 649), QUEST)
        r.home(QUEST)
        return
    if r.has(a, "buy free buy_btn cancel"):
        # A free-pack dialog can be left open when the pre-click guard rejects
        # a changing frame. Cancel it before re-entering the current task.
        r.nav("buy free buy_btn cancel", (522, 649), "shop pack_on daily",
              "shop pack_on weekly", "shop pack_on monthly")
        r.home("shop house")
        return
    if (r.progress.queue and r.progress.queue[0] == "maze" and not r.progress.pending
            and r.has(a, maze.ENTRY_REWARD)
            and (r.progress.data["last_ui"] == maze.START
                 or r.v.read(a, (104, 13, 134, 42), line=True) == "メイズ探索")):
        r.nav(maze.ENTRY_REWARD, (640, 649), maze.START)
        r.home(maze.START)
        return
    for rule in ("dig close", "sale shop_x"):
        if r.has(a, rule):
            r.nav(rule, (640, 650) if rule == "dig close" else (1236, 43), HOME)
            return
    for rule in (QUEST, "exercise house", "mail house", "shop house", "circle house",
                 "missions md", "missions mw", "missions circle_label", "maze house"):
        if r.has(a, rule):
            r.home(rule)
            return
    raise Stop("未知页面，未发送返回操作")


def evidence(r, name):
    try:
        cv2.imwrite(str(OUT / (name + ".png")), r.device.capture())
    except Exception as exc:
        log("capture_unavailable", reason=str(exc))


def new_session(progress, target, reason):
    """Write the restart intent before touching the process. Never kill by name."""
    check_cancel()
    progress.data["restarts"] += 1
    progress.data["interrupted"] = dict(
        step=progress.queue[0] if progress.queue else None,
        last_ui=progress.data["last_ui"], reason=reason, time=time.time())
    if progress.pending and not progress.pending.get("session"):
        progress.pending["session"] = target.created if target else "legacy"
    progress.save()
    log("restart", reason=reason, old_pid=target.pid if target else None,
        tasks=progress.queue, pending=progress.effect)
    binding = restart(target)
    log("rebound", new_pid=binding.pid, hwnd=binding.hwnd)
    # Let Unity finish window creation and DWM switch to the game's swap chain.
    time.sleep(2)
    d = Device(target=binding)
    d.align(startup=True)
    return Daily(d, progress)


def run(r, *, fresh=False, budget=1):
    progress = r.progress
    soft_retries = 0
    reconnects = 0
    while progress.queue or fresh:
        check_cancel()
        step = progress.queue[0] if progress.queue else None
        log("enter", task=step, remaining=progress.queue, last_ui=progress.data["last_ui"])
        try:
            if fresh:
                # A newly launched game must pass through the title/notice flow.
                r.lobby()
                fresh = False
            else:
                recover(r)
            if not step:
                return
            getattr(r, step)()
            r.wait(HOME)
            progress.finish()
            log("done", task=step)
            if not progress.queue:
                return r.device if progress.data.get("close_game") is True else None
            soft_retries = reconnects = 0
            continue
        except RECOVERABLE as exc:
            cause = exc
            # Towers verify both the next floor and the remaining quota after login.
            tower = step == "simulation" and (progress.effect or "").startswith("sim:")
            if isinstance(exc, Disconnected) and not reconnects and (tower or not progress.pending):
                reconnects += 1
                log("reconnect", task=step)
                time.sleep(2)
                try:
                    # After network failure, the old lobby can animate for minutes.
                    # Only an actual title transition counts as a successful reset.
                    r.nav(NETWORK, (640, 547), "title", timeout=45)
                    fresh = True
                    continue
                except RECOVERABLE as error:
                    cause = error
            elif (isinstance(exc, WaitExpired) and not soft_retries and not fresh
                  and not progress.pending and not reconnects):
                soft_retries += 1
                log("recover", task=step)
                try:
                    recover(r)
                    continue
                except (Stop, LostGame, TimeoutError, Stalled) as error:
                    cause = error
            evidence(r, "stalled")
            if budget <= 0:
                log("stopped", reason=str(cause), task=step)
                raise Stop("自动重启额度耗尽，已保留进度") from cause
            budget -= 1
            target = r.device.target
            if isinstance(cause, LostGame) and unique() is None:
                target = None
            r = new_session(progress, target, str(cause))
            progress = r.progress
            soft_retries = reconnects = 0
            fresh = True
        except Exception as exc:
            log("stopped", reason=str(exc))
            evidence(r, "stopped")
            raise


def execute(args):
    if Library.version().lstrip("v") != "5.10.1":
        raise RuntimeError("请使用独立的 MaaFW 5.10.1 环境运行 MGG.cmd")
    if args.command == "align":
        Device(args.launch).align(startup=args.launch)
        return
    progress = Progress()
    if args.command == "resume" and not progress.queue:
        print("没有待恢复的任务")
        return
    for name in ("det.onnx", "rec.onnx", "keys.txt"):
        if not (ROOT / "resource/model/ocr" / name).is_file():
            raise FileNotFoundError(f"缺少 OCR 模型文件 {name}，未启动或终止游戏")
    progress.prepare(args.command, circle_weekly.daily_steps(free_ten.daily_steps(STEPS)), args.close_game)
    target = unique()
    fresh = target is None
    if args.command == "story":
        with TemporaryDirectory() as folder:
            d = Device(target=target)
            d.align()
            r = Daily(d, Progress(folder))
            try:
                story.run(r)
            except Exception:
                evidence(r, "story_stopped")
                raise
        return d if args.close_game and not progress.queue else None
    if args.command == "check-drills":
        if progress.pending:
            raise Stop("上次提交尚待核对，请先执行 resume")
        # A read-only diagnostic should not replace a paused daily journal.
        with TemporaryDirectory() as folder:
            d = Device(args.launch, target=target)
            d.align(startup=fresh)
            r = Daily(d, Progress(folder))
            if fresh:
                r.lobby()
            else:
                recover(r)
            r.check_drills()
        return
    if args.command == "restart":
        r = new_session(progress, target, "manual")
        fresh = True
    else:
        launch = args.launch or args.command == "resume"
        if progress.pending and (not progress.pending.get("session")
                                 or (target and progress.pending["session"] == target.created)):
            if (args.command == "resume" and target and progress.queue[:1] == ["drills"]
                    and progress.pending.get("session") == target.created
                    and (progress.effect or "").startswith("exercise:")):
                d = Device(target=target)
                d.align()
                r = Daily(d, progress)
                if r.has(d.capture(), "score next"):
                    r.nav("score next", (1156, 667), "exercise house", timeout=30)
                    count, _ = r.exercise_count()
                    if progress.effect != f"exercise:{count+1}":
                        raise Stop("演习结算与余次不符")
                    r.ack(f"exercise:{count}")
                    return run(r, budget=args.restarts)
            if (args.command == "resume" and target and progress.queue[:1] in (["maze"], ["circle_weekly"], ["event"])
                    and (progress.effect or "").startswith("maze:")):
                d = Device(target=target)
                d.align()
                r = Daily(d, progress)
                if maze.resume_active(r):
                    return run(r, budget=args.restarts)
            if args.command != "resume" or not args.restarts:
                raise Stop("上次提交结果待核实，需要重登，请使用 restart")
            args.restarts -= 1
            r = new_session(progress, target, "verify pending operation")
            fresh = True
        else:
            d = Device(launch, target=target)
            d.align(startup=fresh)
            r = Daily(d, progress)
    if args.command == "relic":
        r.relic()
        return
    return run(r, fresh=fresh, budget=args.restarts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", default="align",
                        choices=("align", "daily", "resume", "restart", "relic",
                                 "check-drills", "story", *STEPS))
    parser.add_argument("--launch", action="store_true", help="未运行时通过 DMM 启动")
    close_options(parser)
    parser.add_argument("--restarts", type=int, default=1, choices=range(4),
                        help="本次运行最多自动重启几次，0 禁用")
    args = parser.parse_args()
    mutex = win32event.CreateMutex(None, False, "Local\\MaaIntegratedMGG")
    if win32api.GetLastError() == 183:
        raise Stop("已有 MGG 客户端在运行")
    try:
        close_completed(execute(args), log)
    finally:
        mutex.Close()


if __name__ == "__main__":
    main()
