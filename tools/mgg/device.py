"""Native pixel controller. Run each game in a dedicated Python process."""
import ctypes as ct
from pathlib import Path
import time

import cv2
import win32con
import win32gui as gui
from lifecycle import MGG, check_cancel, connect, inspect_window, terminate
from maa.controller import Win32Controller
from maa.define import LoggingLevelEnum, MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "debug/mgg"
SIZE = (1280, 720)
u = ct.windll.user32
u.GetWindowDpiAwarenessContext.restype = ct.c_void_p
u.SetThreadDpiAwarenessContext.restype = ct.c_void_p


class MaaJobFailed(RuntimeError):
    pass


def check_job(job, timeout=10):
    deadline = time.monotonic() + timeout
    while not job.done:
        if time.monotonic() > deadline:
            raise TimeoutError("Maa job timed out")
        time.sleep(.002)
    if not job.succeeded:
        raise MaaJobFailed("Maa job failed")
    return job


class LostGame(RuntimeError):
    pass


class Stalled(RuntimeError):
    pass


class Device:
    client_size = SIZE

    @staticmethod
    def client_point(xy):
        return xy

    def __init__(self, launch=False, *, target=None, game=MGG, folder=OUT,
                 mouse=MaaWin32InputMethodEnum.LegacyEvent,
                 screencap=MaaWin32ScreencapMethodEnum.FramePool):
        if not u.SetThreadDpiAwarenessContext(ct.c_void_p(-4)):
            raise ct.WinError()
        self.game = game
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        Tasker.set_log_dir(self.folder)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        self.target = target or connect(game, launch=launch)
        self.h = self.target.hwnd
        self.pid = self.target.pid
        self.guard()
        self.ctrl = Win32Controller(self.h, screencap, mouse, mouse)
        if not self.ctrl.set_screenshot_use_raw_size(True):
            raise RuntimeError("Maa raw capture unavailable")
        check_job(self.ctrl.post_connection())

    def guard(self):
        h = self.h
        if not gui.IsWindow(h) or inspect_window(h, self.game) != self.target:
            raise LostGame("游戏窗口丢失或已被替换")
        if gui.IsIconic(h):
            raise RuntimeError("窗口已最小化，暂停操作")
        context = ct.c_void_p(u.GetWindowDpiAwarenessContext(h))
        if u.GetAwarenessFromDpiAwarenessContext(context) != 2:
            raise RuntimeError("目标不支持每显示器 DPI 感知，无法保证物理像素映射")

    def close_game(self):
        self.guard()
        return terminate(self.target, self.game, graceful=True)

    def capture(self, calibration=False):
        for _ in range(3):
            self.guard()
            try:
                a = check_job(self.ctrl.post_screencap()).get()
            except MaaJobFailed:
                a = None
            if a is not None and a.size:
                break
            time.sleep(.3)
        else:
            raise Stalled("连续三次未获得有效帧")
        if not calibration and (a.shape[1::-1] != SIZE or gui.GetClientRect(self.h)[2:] != SIZE):
            raise RuntimeError("游戏尺寸发生变化，请重新校准")
        return a

    def align(self, *, startup=False):
        h = self.h
        if gui.GetWindowPlacement(h)[1] == win32con.SW_SHOWMAXIMIZED:
            self.guard()
            check_cancel()
            gui.ShowWindow(h, win32con.SW_RESTORE)
            deadline = time.monotonic() + 3
            while gui.GetWindowPlacement(h)[1] == win32con.SW_SHOWMAXIMIZED:
                check_cancel()
                if time.monotonic() >= deadline:
                    raise RuntimeError("游戏窗口未能退出最大化")
                time.sleep(.05)
            self.guard()
        if startup:
            # Unity may expose its HWND before the swap chain has any content.
            deadline = time.monotonic()+45
            while time.monotonic() < deadline:
                check_cancel()
                try:
                    if self.capture(True).std() >= 2:
                        break
                except Stalled:
                    pass
                time.sleep(.5)
            else:
                raise Stalled("等待首个有效游戏画面超时")
        for attempt in range(5):
            a = self.capture(True)
            w, height = a.shape[1::-1]
            l, t, r, b = gui.GetWindowRect(h)
            print(f"pid={self.pid} hwnd={h} dpi={u.GetDpiForWindow(h)} "
                  f"outer={r-l}x{b-t} raw={w}x{height}", flush=True)
            if attempt == 0:
                cv2.imwrite(str(self.folder / "initial.png"), a)
            # A restored Unity window may still supply a cropped or stale frame.
            # Resize from actual client geometry, never from that frame.
            cw, ch = gui.GetClientRect(h)[2:]
            if cw <= 0 or ch <= 0 or ((cw, ch) == SIZE and (w, height) != SIZE):
                time.sleep(.4)
                continue
            if (cw, ch) == SIZE and (w, height) == SIZE:
                for _ in range(2):
                    time.sleep(.12)
                    a = self.capture()
                if a.std() < 2:
                    time.sleep(.75)
                    continue
                cv2.imwrite(str(self.folder / "aligned.png"), a)
                return a
            if attempt < 4:
                self.guard()
                gui.SetWindowPos(h, 0, 0, 0, r-l+SIZE[0]-cw, b-t+SIZE[1]-ch, 0x16)
                time.sleep(.65)
        raise RuntimeError("未能校准到原生 1280×720，禁止点击")


if __name__ == "__main__":
    Device().align()
