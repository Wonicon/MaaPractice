"""Short, cooperative loans of the physical mouse for Maa LegacyEvent."""
from contextlib import contextmanager
import time

import win32api as api
import win32con as con
import win32gui as gui

from device import u
from lifecycle import check_cancel, pid_of

IDLE_SECONDS = .85
BUTTONS = (1, 2, 4, 5, 6, con.VK_CONTROL, con.VK_SHIFT, con.VK_MENU,
           con.VK_LWIN, con.VK_RWIN)
CLASS = "MaaIntegrated.LegacyNotice"
_registered = False


def _paint(h, msg, w, l):
    if msg == con.WM_NCHITTEST:
        return con.HTTRANSPARENT
    if msg != con.WM_PAINT:
        return gui.DefWindowProc(h, msg, w, l)
    dc, paint = gui.BeginPaint(h)
    try:
        rect = gui.GetClientRect(h)
        brush = gui.CreateSolidBrush(api.RGB(17, 32, 52))
        gui.FillRect(dc, rect, brush)
        gui.DeleteObject(brush)
        width, height = rect[2:]
        gui.SetBkMode(dc, con.TRANSPARENT)
        for text, top, size, color in [
                (gui.GetWindowText(h), .14, .245, (255, 255, 255)),
                ("请暂停移动  ·  操作后自动归位  ·  Esc 停止", .53, .157, (171, 231, 247))]:
            spec = gui.LOGFONT()
            spec.lfFaceName = "Microsoft YaHei UI"
            spec.lfHeight = -round(size*height)
            spec.lfWeight = 600 if top < .5 else 400
            font = gui.CreateFontIndirect(spec)
            prev = gui.SelectObject(dc, font)
            try:
                gui.SetTextColor(dc, api.RGB(*color))
                gui.DrawText(dc, text, -1, (0, round(height*top), width, height),
                             con.DT_CENTER | con.DT_SINGLELINE | con.DT_NOPREFIX)
            finally:
                gui.SelectObject(dc, prev)
                gui.DeleteObject(font)
    finally:
        gui.EndPaint(h, paint)
    return 0


@contextmanager
def notice(label="MGG"):
    """No activation, taskbar item, keyboard hook or interception of clicks."""
    global _registered
    instance = api.GetModuleHandle(None)
    if not _registered:
        cls = gui.WNDCLASS()
        cls.hInstance, cls.lpszClassName, cls.lpfnWndProc = instance, CLASS, _paint
        gui.RegisterClass(cls)
        _registered = True
    monitor = api.MonitorFromPoint(gui.GetCursorPos(), con.MONITOR_DEFAULTTONEAREST)
    left, top, right, bottom = api.GetMonitorInfo(monitor)["Monitor"]
    style = (con.WS_EX_LAYERED | con.WS_EX_TRANSPARENT | con.WS_EX_NOACTIVATE
             | con.WS_EX_TOOLWINDOW | con.WS_EX_TOPMOST)
    h = gui.CreateWindowEx(style, CLASS, f"{label} 即将使用鼠标", con.WS_POPUP, left, top,
                           1, 1, 0, 0, instance, None)
    try:
        scale = min(u.GetDpiForWindow(h)/96, (right-left)/420)
        width, height, radius = (round(n*scale) for n in (392, 102, 22))
        gui.SetWindowRgn(h, gui.CreateRoundRectRgn(0, 0, width+1, height+1,
                                                   radius, radius), False)
        gui.SetLayeredWindowAttributes(h, 0, 213, con.LWA_ALPHA)
        gui.SetWindowPos(h, con.HWND_TOPMOST, (left+right-width)//2, (top+bottom-height)//2,
                         width, height, con.SWP_SHOWWINDOW | con.SWP_NOACTIVATE)
        gui.UpdateWindow(h)
        yield h
    finally:
        gui.DestroyWindow(h)


def busy():
    return any(u.GetAsyncKeyState(k) & 0x8000 for k in BUTTONS)


def quiet(timeout=60, idle=IDLE_SECONDS):
    """Restart the quiet interval on every movement, held button or focus change."""
    start = since = time.monotonic()
    last = None
    while time.monotonic()-start < timeout:
        gui.PumpWaitingMessages()
        check_cancel()
        sample = (gui.GetCursorPos(), gui.GetForegroundWindow(), api.GetLastInputInfo())
        if sample != last or busy() or not sample[1]:
            since = time.monotonic()
        elif time.monotonic()-since >= idle:
            return sample
        last = sample
        time.sleep(.025)
    raise RuntimeError("鼠标持续使用中，已暂停任务")


def over_window(game, point):
    hit = gui.WindowFromPoint(point)
    return hit == game or (hit and gui.IsChild(game, hit)
                           and gui.GetClassName(game) == "Chrome_WidgetWin_1"
                           and gui.GetClassName(hit) == "Chrome_RenderWidgetHostHWND")


class Mouse:
    def __init__(self, game, xy):
        self.game = game
        self.xy = xy
        self.position, self.focus, self.last_input = quiet()
        self.focus_pid = pid_of(self.focus)
        self.raised = False
        self.point = gui.ClientToScreen(game, xy)
        self.submitted = False

    def foreground(self, log):
        self.log = log
        self.expected_focus = self.focus
        if self.focus == self.game and over_window(self.game, self.point):
            return
        check_cancel()
        if (busy() or api.GetLastInputInfo() != self.last_input
                or gui.GetForegroundWindow() != self.focus):
            return
        u.SetForegroundWindow(self.game)
        until = time.monotonic() + .35
        while time.monotonic() < until:
            gui.PumpWaitingMessages()
            active = gui.GetForegroundWindow()
            if active == self.game:
                self.expected_focus = self.game
                break
            if active not in (0, self.focus) or api.GetLastInputInfo() != self.last_input:
                break
            time.sleep(.015)
        # Windows can deny activation even while idle. Temporarily raise the
        # bound game without activating it. Restore its band on every exit.
        if (not over_window(self.game, self.point)
                and gui.GetForegroundWindow() == self.focus
                and api.GetLastInputInfo() == self.last_input
                and gui.GetCursorPos() == self.position and not busy()
                and not gui.IsIconic(self.game)
                and not gui.GetWindowLong(self.game, con.GWL_EXSTYLE) & con.WS_EX_TOPMOST):
            check_cancel()
            gui.SetWindowPos(self.game, con.HWND_TOPMOST, 0, 0, 0, 0,
                             con.SWP_NOMOVE | con.SWP_NOSIZE | con.SWP_NOACTIVATE)
            self.raised = True
            time.sleep(.08)
            log("raise_window", visible=over_window(self.game, self.point))
        log("foreground", activated=gui.GetForegroundWindow() == self.game,
            visible=over_window(self.game, self.point))

    def ready(self):
        check_cancel()
        checks = {
            "idle": not busy(),
            "cursor": gui.GetCursorPos() == self.position,
            "input": api.GetLastInputInfo() == self.last_input,
            "focus": gui.GetForegroundWindow() == self.expected_focus,
            "position": gui.ClientToScreen(self.game, self.xy) == self.point,
            "visible": over_window(self.game, self.point),
        }
        failed = [key for key, ok in checks.items() if not ok]
        if failed:
            self.log("input_changed", failed=failed)
        return not failed

    def end_swipe(self):
        # LegacyEvent normalizes drag coordinates across the virtual desktop.
        # Rounding on a secondary monitor can leave it one physical pixel off.
        actual = gui.GetCursorPos()
        if max(abs(x-y) for x, y in zip(actual, self.point)) <= 1:
            self.point = actual

    def restore(self):
        # If the user took over during the click, don't take the pointer back.
        time.sleep(.055)
        until = time.monotonic() + .18
        while gui.GetCursorPos() == self.point and busy() and time.monotonic() < until:
            gui.PumpWaitingMessages()
            time.sleep(.015)
        here = gui.GetCursorPos()
        other = here != self.point and here != self.position
        if not other and here == self.point and not busy():
            api.SetCursorPos(self.position)
        # Windows may finish cross-thread activation asynchronously.
        for _ in range(2):
            if (other or gui.GetCursorPos() not in (self.point, self.position)
                    or gui.GetForegroundWindow() != self.game or self.focus == self.game
                    or not gui.IsWindow(self.focus) or pid_of(self.focus) != self.focus_pid
                    or gui.IsIconic(self.focus) or busy()):
                break
            u.SetForegroundWindow(self.focus)
            until = time.monotonic() + .2
            while gui.GetForegroundWindow() in (0, self.game) and time.monotonic() < until:
                gui.PumpWaitingMessages()
                time.sleep(.01)
        return dict(cursor_restored=gui.GetCursorPos() == self.position,
                    focus_restored=gui.GetForegroundWindow() == self.focus,
                    cursor_taken=other, input_busy=busy())


@contextmanager
def legacy_input(hwnd, xy, log, label="MGG"):
    with notice(label):
        mouse = Mouse(hwnd, xy)
        try:
            mouse.foreground(log)
            yield mouse
        finally:
            if mouse.raised and gui.IsWindow(hwnd):
                gui.SetWindowPos(hwnd, con.HWND_NOTOPMOST, 0, 0, 0, 0,
                                 con.SWP_NOMOVE | con.SWP_NOSIZE | con.SWP_NOACTIVATE)
            if mouse.submitted:
                log('restore', **mouse.restore())
            elif (mouse.focus != hwnd and gui.GetForegroundWindow() == hwnd
                  and api.GetLastInputInfo() == mouse.last_input and not busy()
                  and gui.IsWindow(mouse.focus) and pid_of(mouse.focus) == mouse.focus_pid):
                u.SetForegroundWindow(mouse.focus)
                # No click was sent, so leave the pointer alone.
