"""Sequential local Edge PWA accounts. All game logic sees native 720p."""
import ctypes as ct
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

import win32con
import win32com.client
from win32com.propsys import propsys, pscon

import tech_runtime as rt
from device import Device, ROOT, SIZE, gui, u, MaaWin32ScreencapMethodEnum
from legacy import quiet
from lifecycle import check_cancel, close_completed, pid_of
from progress import Progress
from tech_runtime import Stop, anchor, log

CONFIG = ROOT / "tech-pwa.local.json"
APP = "play.games.dmm.co.jp-E5561808_ady504z2ambty!App"
TOP = 48
SESSION = "MaaTechPwa720"
u.GetPropW.restype = ct.c_void_p


@dataclass(frozen=True)
class Account:
    profile: str
    title: str
    shortcut: str

    def validate(self):
        path = Path(self.shortcut)
        if not path.is_absolute() or path.suffix.lower() != ".lnk" or not path.is_file():
            raise Stop("PWA 快捷方式不存在")
        link = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
        if (Path(link.TargetPath).name.lower() != "msedge_proxy.exe"
                or f'--profile-directory="Profile {self.profile}"' not in link.Arguments
                or "--app-id=alpjngccphakbgecojllmjkjoadfjmgd" not in link.Arguments.split()):
            raise Stop("快捷方式与指定的 TECH PWA 配置不符")


def accounts(path=CONFIG):
    if not path.exists():
        return []
    data = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(data, list):
        raise Stop("PWA 配置需要账号数组")
    result = []
    for row in data:
        if (not isinstance(row, dict) or set(row) != {"profile", "shortcut", "title"}
                or not all(isinstance(v, str) and v.strip() for v in row.values())
                or not re.fullmatch("[1-9][0-9]*", row["profile"])):
            raise Stop("PWA 本地配置格式错误")
        account = Account(**row)
        if any(a.profile == account.profile or a.title == account.title for a in result):
            raise Stop("PWA 配置或窗口标题重复")
        account.validate()
        result.append(account)
    return result


def windows():
    result = []

    def visit(h, _):
        if gui.IsWindowVisible(h) and gui.GetClassName(h) == "Chrome_WidgetWin_1":
            store = propsys.SHGetPropertyStoreForWindow(h, propsys.IID_IPropertyStore)
            if store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() == APP:
                result.append(h)

    gui.EnumWindows(visit, None)
    return result


@dataclass(frozen=True)
class Window:
    account: Account
    hwnd: int
    pid: int
    created: int

    def verify(self):
        h = self.hwnd
        if (windows() != [h] or gui.GetWindowText(h) != self.account.title
                or pid_of(h) != self.pid or u.GetPropW(h, SESSION) != self.created):
            raise Stop("PWA 窗口或账号变化，停止操作")

    def close(self):
        self.verify()
        gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
        until = time.monotonic()+20
        while time.monotonic() < until:
            check_cancel()
            if not gui.IsWindow(self.hwnd) and not windows():
                return "WM_CLOSE"
            time.sleep(.25)
        raise Stop("未确认 PWA 已退出，不切换账号")


def connect(account, resume):
    current = windows()
    if current:
        h = current[0]
        stamp = u.GetPropW(h, SESSION)
        if not resume or not stamp:
            raise Stop("已有 TECH PWA 窗口，请先关闭")
    else:
        check_cancel()
        os.startfile(account.shortcut)
        until = time.monotonic()+60
        while True:
            check_cancel()
            current = windows()
            if len(current) > 1 or time.monotonic() >= until:
                raise Stop("无法确认唯一的 TECH PWA 窗口")
            if current and gui.GetWindowText(current[0]) == account.title:
                h = current[0]
                break
            time.sleep(.3)
        # Edge can share a process across windows. A property dies with its HWND.
        stamp = secrets.randbits(62)+1
        if not u.SetPropW(h, SESSION, ct.c_void_p(stamp)):
            raise ct.WinError()
    target = Window(account, h, pid_of(h), stamp)
    target.verify()
    if u.GetPropW(h, SESSION+"Aligned") != stamp:
        gui.ShowWindow(h, win32con.SW_SHOWMAXIMIZED)
        time.sleep(1)
    return target


# Static BGR regions from opposite corners of a native 1280x720 title.
SIGNATURES = (
    (32, 628, 66, 62, "19242bacf79d19fd33b269991a4497ddf9ba9621072ad555e870e2626a1465f3"),
    (1194, 33, 43, 38, "d0a45452bc7a0419af7984cd340c86d170a81231885506b67f52bb4fa4d9c0e9"),
)


def calibrated(a):
    return (anchor(a, "title") and anchor(a, "title_menu")
            and all(hashlib.sha256(a[y:y+h, x:x+w].tobytes()).hexdigest() == digest
                    for x, y, w, h, digest in SIGNATURES))


def canvas(raw, size):
    if raw.shape[1::-1] != size or size[0] < SIZE[0] or size[1] < TOP+SIZE[1]:
        raise Stop("PWA 原始帧尺寸不符")
    return raw[TOP:TOP+SIZE[1], :SIZE[0]].copy()


class PwaDevice(Device):
    try_first_ex = True

    def __init__(self, target):
        self.client_size = gui.GetClientRect(target.hwnd)[2:]
        super().__init__(target=target, game=rt.TECH, folder=rt.OUT,
                         screencap=MaaWin32ScreencapMethodEnum.PrintWindow)

    def guard(self):
        self.target.verify()
        if (gui.GetWindowPlacement(self.h)[1] != win32con.SW_SHOWMAXIMIZED
                or u.GetDpiForWindow(self.h) != 144 or gui.GetClientRect(self.h)[2:] != self.client_size):
            raise Stop("需要保持 PWA 最大化、Windows 150% 和 Edge 67%")

    def capture(self):
        return canvas(super().capture(calibration=True), self.client_size)

    @staticmethod
    def client_point(xy):
        x, y = xy
        if not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            raise Stop("PWA 点击超出画布")
        return x, y+TOP

    def align(self, *, startup=False):
        # Edge can suspend animation completely while the PWA is occluded.
        if gui.GetForegroundWindow() != self.h:
            quiet()
            self.guard()
            if not u.SetForegroundWindow(self.h):
                raise Stop("PWA 无法切换到前台，请激活游戏窗口后续跑")
            time.sleep(.4)
        if u.GetPropW(self.h, SESSION+"Aligned") == self.target.created:
            return
        until = time.monotonic()+90
        while time.monotonic() < until:
            check_cancel()
            a = self.capture()
            if calibrated(a):
                if not u.SetPropW(self.h, SESSION+"Aligned", ct.c_void_p(self.target.created)):
                    raise ct.WinError()
                log("pwa_aligned", size=self.client_size, crop=[0, TOP, *SIZE])
                return
            time.sleep(.4)
        raise Stop("未找到 720p 标题画面，请检查登录、缩放和加载状态")

    def close_game(self):
        return self.target.close()


def execute(args, run, recover_receipt):
    selected = accounts()
    if not selected:
        print("未配置 TECH PWA，跳过")
        return
    if args.profile:
        selected = [a for a in selected if a.profile == args.profile]
        if not selected:
            raise Stop("未配置指定的 PWA 账号")
    if not u.SetThreadDpiAwarenessContext(ct.c_void_p(-4)):
        raise ct.WinError()
    base = rt.OUT
    try:
        for account in selected:
            rt.OUT = base / "pwa" / account.profile
            tasks = (*rt.STEPS, "event") if args.event else rt.STEPS
            progress = Progress(rt.OUT, steps=(*rt.STEPS, "event"))
            resume = bool(progress.queue)
            if resume and ("event" in progress.queue) != args.event:
                raise Stop("上次 PWA 队列未完成，请保持相同的 --event 选项续跑")
            log("pwa_start", profile=account.profile, resume=resume)
            target = connect(account, resume)
            if not resume:
                progress.start(tasks, close_game=True)
            budget = args.restarts
            if resume:
                recover_receipt(progress, target, PwaDevice)
            if progress.pending and progress.pending.get("session") == target.created:
                if not budget:
                    raise Stop("上次提交需重开 PWA 核对")
                target = reopen(progress, target, "verify pending operation")
                budget -= 1
            device = run(progress, target, startup=True, budget=budget, factory=PwaDevice,
                         reopen=reopen)
            if device is None:
                raise Stop("PWA 未返回可关闭的窗口，拒绝切换账号")
            close_completed(device, log)
    finally:
        rt.OUT = base


def reopen(progress, target, reason):
    log("pwa_restart", reason=reason)
    target.close()
    progress.data["restarts"] += 1
    progress.save()
    return connect(target.account, False)
