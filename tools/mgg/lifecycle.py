"""Explicitly scoped Win32 process lifetime and launcher protocol."""
import ctypes as ct
from dataclasses import dataclass
import os
from pathlib import Path
import time

import win32api
import win32event
import win32gui as gui
import win32process


@dataclass(frozen=True)
class Game:
    exe: str
    window_class: str
    titles: tuple[str, ...]
    uri: str


MGG = Game("muv_luv_girlsgardenx_cl.exe", "UnityWndClass",
           ("マブラヴ・ガールズガーデン", "マブラヴ・ガールズガーデンX"),
           "dmmgameplayer://play/ACL/muv_luv_girlsgardenx_cl/cl/win")


def check_cancel():
    if win32api.GetAsyncKeyState(0x1B) & 0x8000:
        raise KeyboardInterrupt("Esc")


@dataclass(frozen=True)
class Binding:
    hwnd: int
    pid: int
    path: Path
    created: str


def pid_of(h):
    return win32process.GetWindowThreadProcessId(h)[1]


def identity(handle, hwnd, pid):
    buf = ct.create_unicode_buffer(32768)
    size = ct.c_ulong(len(buf))
    if not ct.windll.kernel32.QueryFullProcessImageNameW(
            ct.c_void_p(int(handle)), 0, buf, ct.byref(size)):
        raise ct.WinError()
    stamp = win32process.GetProcessTimes(handle)["CreationTime"].isoformat()
    return Binding(hwnd, pid, Path(buf.value), stamp)


def inspect_window(h, game=MGG):
    if (not gui.IsWindowVisible(h) or gui.GetClassName(h) != game.window_class
            or gui.GetWindowText(h) not in game.titles):
        return None
    pid = pid_of(h)
    handle = win32api.OpenProcess(0x1000, False, pid)
    try:
        binding = identity(handle, h, pid)
        return binding if binding.path.name.casefold() == game.exe.casefold() else None
    finally:
        handle.Close()


def unique(game=MGG):
    matches = []

    def visit(h, _):
        try:
            candidate = inspect_window(h, game)
        except win32api.error:
            if gui.IsWindow(h):
                raise
            return
        if candidate:
            matches.append(candidate)

    gui.EnumWindows(visit, None)
    if len(matches) > 1:
        raise RuntimeError("多个游戏窗口，拒绝绑定或终止")
    return matches[0] if matches else None


def already_running(game):
    # A mod console can precede Unity by a minute. Avoid a duplicate launch.
    for pid in win32process.EnumProcesses():
        try:
            handle = win32api.OpenProcess(0x1000, False, pid)
            try:
                if identity(handle, 0, pid).path.name.casefold() == game.exe.casefold():
                    return True
            finally:
                handle.Close()
        except (OSError, win32api.error):
            continue
    return False


def connect(game=MGG, *, launch=False, timeout=None):
    if timeout is None:
        timeout = 180 if launch else 3
    deadline = time.monotonic() + timeout
    while True:
        check_cancel()
        current = unique(game)
        if current:
            return current
        if launch and not already_running(game):
            os.startfile(game.uri)
            launch = False
        if time.monotonic() >= deadline:
            raise TimeoutError("未找到唯一的游戏窗口，请检查启动器")
        time.sleep(.75)


def terminate(target, game=MGG):
    """Use the same handle for the identity check, termination and exit wait."""
    handle = win32api.OpenProcess(0x1000 | 0x100000 | 1, False, target.pid)
    try:
        if (identity(handle, target.hwnd, target.pid) != target or unique(game) != target
                or win32event.WaitForSingleObject(handle, 0) != win32event.WAIT_TIMEOUT):
            raise RuntimeError("目标身份发生变化，取消终止")
        win32api.TerminateProcess(handle, 1)
        if win32event.WaitForSingleObject(handle, 15000) != win32event.WAIT_OBJECT_0:
            raise TimeoutError("原进程尚未退出，取消重启")
    finally:
        handle.Close()


def restart(target, game=MGG):
    check_cancel()
    if target:
        terminate(target, game)
        time.sleep(3)
    new = connect(game, launch=True)
    if target and (new.path != target.path or new.created == target.created):
        raise RuntimeError("重启后进程身份不符合预期，停止")
    return new
