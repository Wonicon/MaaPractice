"""Techcronoss CLI. Resume only the unfinished queue from a verified lobby."""
import argparse
import sys
import time

import cv2
import win32api
import win32event
import win32gui as gui
from maa.library import Library

from device import Device, LostGame, ROOT, Stalled
from lifecycle import check_cancel, close_completed, close_options, connect, restart, unique
from progress import Progress
from tech_runtime import OUT, STEPS, TECH, Stop, WaitExpired, log
from tech_tasks import Daily

RECOVERABLE = (WaitExpired, LostGame, TimeoutError, Stalled)
OCR = ROOT / "resource_tech/model/ocr"
TASKS = (*STEPS, "event", "stamp", "episode")


def evidence(device, name):
    if device is None:
        return
    try:
        cv2.imwrite(str(device.folder / (name + ".png")), device.capture())
    except Exception as exc:
        log("capture_unavailable", reason=str(exc))


def new_session(progress, target, reason, *, manual=False):
    """Never let a stale binding authorize terminating a replacement process."""
    check_cancel()
    if progress.pending and not progress.pending.get("session") and target is None:
        # A migrated pending record has no process stamp. Establish one before
        # asking lifecycle to require a different process on return.
        target = connect(TECH, launch=True)
    current = unique(TECH)
    if current is not None and current != target:
        raise Stop("游戏窗口已被替换，取消重启")
    if current and not manual and gui.IsIconic(current.hwnd):
        raise Stop("窗口已最小化，取消自动重启")
    progress.data["restarts"] += 1
    progress.data["interrupted"] = dict(
        step=progress.queue[0] if progress.queue else None,
        last_ui=progress.data["last_ui"], reason=reason, time=time.time())
    if progress.pending and not progress.pending.get("session"):
        progress.pending["session"] = target.created
    progress.save()
    log("restart", reason=reason, old_pid=current.pid if current else None,
        tasks=progress.queue, pending=progress.effect)
    binding = restart(current, TECH)
    if target and (binding.path != target.path or binding.created == target.created):
        raise Stop("重启后不能确认新进程，已保留进度")
    log("rebound", new_pid=binding.pid, hwnd=binding.hwnd)
    time.sleep(2)
    return binding


def native_device(target):
    return Device(target=target, game=TECH, folder=OUT)


def recover_receipt(progress, target, factory):
    if (progress.pending
            and progress.pending.get("session") == target.created
            and (progress.effect in ("free_stone", "raid") or progress.effect.startswith("train:"))):
        # Preserve an existing receipt in the process that submitted it.
        import stone
        import training
        import raid
        device = factory(target)
        device.align()
        runner = Daily(device, progress)
        receipt = device.capture()
        if (progress.queue[:1] == ["stone"] and progress.effect == "free_stone"
                and runner.has(receipt, "fs_receipt")):
            stone.confirm_receipt(runner, receipt)
        elif (progress.queue[:1] == ["raid"] and progress.effect == "raid"
                and runner.has(receipt, raid.RESULT)):
            raid.finish_result(runner, raid.RESULT)
        elif (progress.queue[:1] == ["raid"] and progress.effect == "raid"
                and progress.data.get("observations", {}).get("raid", {}).get("result")
                and runner.has(receipt, raid.LIST)):
            raid.check_debit(runner)
        elif (progress.queue[:1] == ["reinforce"] and progress.effect.startswith("train:")
                and runner.has(receipt, "tr_result")):
            course = progress.effect.split(":")[1]
            record = progress.data.get("observations", {}).get(progress.effect, {})
            if course in training.COURSES and record.get("count") == 2:
                training.finish_sweep(runner, "tr_map_"+course, record["before"], record["cost"])


def run(progress, target, *, startup, budget, factory=native_device, reopen=None):
    device = runner = None
    retried = task_returned = False
    while True:
        check_cancel()
        step = progress.queue[0] if progress.queue else None
        log("enter", task=step, remaining=progress.queue, last_ui=progress.data["last_ui"])
        try:
            if runner is None:
                if progress.pending and progress.pending.get("session") in (None, target.created):
                    raise Stop("必须在新进程核对上次提交，已保留进度")
                device = factory(target)
                device.align(startup=startup)
                runner = Daily(device, progress)
            runner.lobby(startup=startup)
            startup = False
            if step is None:  # Manual restart without a queue.
                return
            if step != "login" and not task_returned:
                getattr(runner, step)()
                if progress.pending:
                    raise Stop("任务已返回但提交尚未核实，请使用 resume")
                # A delayed lobby after a completed task must not replay the task.
                task_returned = True
            runner.wait("home")
            progress.finish()
            log("done", task=step)
            if not progress.queue:
                return device if progress.data.get("close_game") is True else None
            retried = task_returned = False
        except RECOVERABLE as exc:
            if (isinstance(exc, WaitExpired) and not startup and not retried
                    and not progress.pending and runner is not None):
                # lobby() only navigates known screens. A Stop there ends the run.
                retried = True
                log("recover", task=step, reason=str(exc))
                continue
            evidence(device, "stalled")
            if not budget:
                log("stopped", task=step, reason=str(exc))
                raise Stop(f"自动重启额度耗尽，已保留进度。{exc}") from exc
            budget -= 1
            target = (reopen or new_session)(progress, target, str(exc))
            device = runner = None
            startup = True
            retried = False
        except Exception as exc:
            log("stopped", task=step, reason=str(exc))
            evidence(device, "stopped")
            raise


def execute(args):
    dll = ROOT / ".mgg-lib/maa/bin/MaaFramework.dll"
    if (Library.framework_libpath.resolve() != dll.resolve()
            or Library.version().lstrip("v") != "5.10.1"):
        raise Stop("请使用独立的 MaaFW 5.10.1 环境运行 Tech.cmd")
    if args.command == "align":
        Device(args.launch, game=TECH, folder=OUT).align(startup=args.launch)
        return
    if args.command != "pwa":
        progress = Progress(OUT, steps=TASKS)
        if args.command == "resume" and not progress.queue:
            print("没有待恢复的任务")
            return
    for name in ("det.onnx", "rec.onnx", "keys.txt"):
        if not (OCR / name).is_file() or not (OCR / name).stat().st_size:
            raise Stop(f"缺少 OCR 模型文件 {OCR / name}，未启动或终止游戏")
    if args.command == "pwa":
        import pwa
        return pwa.execute(args, run, recover_receipt)
    progress.prepare(args.command, STEPS, args.close_game)

    target = unique(TECH)
    startup = target is None
    budget = args.restarts
    if args.command == "restart":
        target = new_session(progress, target, "manual", manual=True)
        startup = True
    else:
        if target is None:
            target = connect(TECH, launch=args.launch or args.command == "resume")
        if args.command == "resume":
            recover_receipt(progress, target, native_device)
        if progress.pending and (not progress.pending.get("session")
                                 or progress.pending["session"] == target.created):
            if not budget:
                raise Stop("上次提交需在新进程核对，请使用 restart")
            budget -= 1
            target = new_session(progress, target, "verify pending operation")
            startup = True
    return run(progress, target, startup=startup, budget=budget)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Techcronoss 日常与进度恢复，默认仅校准窗口",
        epilog="daily 按顺序执行 " + " → ".join(STEPS)
               + "。event 单独执行季节活动。stamp 单独执行末格集章活动。episode 单独执行角色好感与剧情领奖。"
                 "resume 继续未完成的任务。restart 会强制结束已核实的游戏进程，通过 DMM 重开并续跑。")
    parser.add_argument("command", nargs="?", default="align",
                        choices=("align", "pwa", "daily", "resume", "restart", *TASKS))
    parser.add_argument("--launch", action="store_true", help="未运行时通过 DMM 启动")
    parser.add_argument("--profile", help="仅执行指定编号的 PWA 账号")
    parser.add_argument("--event", action="store_true", help="PWA 日常后追加季节活动")
    close_options(parser)
    parser.add_argument("--restarts", type=int, default=1, choices=range(4),
                        help="本次运行最多自动重启几次，0 禁用。手动 restart 另计")
    args = parser.parse_args(argv)
    if args.command != "pwa" and (args.profile or args.event):
        parser.error("--event 和 --profile 仅支持 pwa")
    if args.command == "pwa" and args.close_game is False:
        parser.error("PWA 串行运行不支持 --keep-open")
    mutex = win32event.CreateMutex(None, False, r"Local\MaaIntegratedMGG")
    try:
        if win32api.GetLastError() == 183:
            raise Stop("已有 MGG 或 Tech 客户端在运行")
        close_completed(execute(args), log)
    finally:
        mutex.Close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("用户已停止操作")
    except (OSError, RuntimeError, ValueError, win32api.error) as exc:
        sys.exit(f"Tech 已停止。{exc}")
