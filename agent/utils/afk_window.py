"""独立的临时窗口管理进程。只允许修改已连接的异环本地游戏窗口。"""

import ctypes
import json
import sys
import time
from ctypes import wintypes as wt
from pathlib import Path

if __name__ == "__main__":
    # 发行包内嵌 Python 使用 ._pth，不会自动加入脚本目录。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import win32_process as win
else:
    from . import win32_process as win


class Placement(ctypes.Structure):
    _fields_ = [
        ("length", wt.UINT),
        ("flags", wt.UINT),
        ("showCmd", wt.UINT),
        ("ptMinPosition", wt.POINT),
        ("ptMaxPosition", wt.POINT),
        ("rcNormalPosition", wt.RECT),
    ]


user = win.user32
for fn in (user.GetWindowPlacement, user.SetWindowPlacement):
    fn.argtypes = [wt.HWND, ctypes.POINTER(Placement)]
    fn.restype = wt.BOOL
user.IsHungAppWindow.argtypes = [wt.HWND]
user.IsHungAppWindow.restype = wt.BOOL
TARGET = (1280, 720)
FRAME_MASK = win.WS_CAPTION | win.WS_POPUP


def window_pid(hwnd):
    pid = wt.DWORD()
    if not user.IsWindow(hwnd) or not user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
        raise RuntimeError("invalid window")
    return pid.value


def game_pid(hwnd):
    pid = window_pid(hwnd)
    if (
        win.get_class_name(hwnd) != "UnrealWindow"
        or win.get_window_text(hwnd).strip() not in ("异环", "NTE")
        or pid not in win.get_pids_by_name("HTGame.exe")
        or not user.IsWindowVisible(hwnd)
    ):
        raise RuntimeError("not a local HTGame window")
    return pid


class GameWindow:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.pid = game_pid(hwnd)
        if user.IsHungAppWindow(hwnd):
            raise RuntimeError("window is not responding")
        self.placement = Placement(length=ctypes.sizeof(Placement))
        if not user.GetWindowPlacement(hwnd, ctypes.byref(self.placement)):
            raise RuntimeError("cannot read placement")
        self.style = user.GetWindowLongW(hwnd, win.GWL_STYLE) & 0xFFFFFFFF
        self.rect = win.get_window_rect(hwnd)
        self.size = win.get_client_size(hwnd)
        self.iconic = bool(user.IsIconic(hwnd))
        self.zoomed = bool(user.IsZoomed(hwnd))
        self.changed = False
        if not self.style or not self.rect or not self.size:
            raise RuntimeError("incomplete window state")

    def resize(self):
        if self.size == TARGET and not self.iconic and not self.zoomed and self.style & win.WS_CAPTION:
            return
        self.changed = True
        if not win.resize_client_area(self.hwnd, *TARGET, center=True, tolerance=0):
            raise RuntimeError("cannot set 1280x720")
        if win.get_client_size(self.hwnd) != TARGET:
            raise RuntimeError("client size verification failed")

    def restore(self):
        if not self.changed:
            return True
        h = self.hwnd
        # 原窗口关闭或句柄被复用时，不能将原尺寸应用到新窗口。
        if not user.IsWindow(h) or window_pid(h) != self.pid:
            return False
        current = user.GetWindowLongW(h, win.GWL_STYLE) & 0xFFFFFFFF
        flags = win.SWP_NOZORDER | win.SWP_NOACTIVATE
        if (current ^ self.style) & FRAME_MASK:
            restored = (current & ~FRAME_MASK) | (self.style & FRAME_MASK)
            user.SetWindowLongW(h, win.GWL_STYLE, wt.LONG(restored).value)
            user.SetWindowPos(h, None, 0, 0, 0, 0, flags | win.SWP_FRAMECHANGED | win.SWP_NOSIZE | win.SWP_NOMOVE)
        if not user.SetWindowPlacement(h, ctypes.byref(self.placement)):
            return False
        if not self.iconic and not self.zoomed:
            x, y, right, bottom = self.rect
            if not user.SetWindowPos(h, None, x, y, right - x, bottom - y, flags):
                return False
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            restored_style = user.GetWindowLongW(h, win.GWL_STYLE)
            if (
                not ((restored_style ^ self.style) & FRAME_MASK)
                and bool(user.IsIconic(h)) == self.iconic
                and bool(user.IsZoomed(h)) == self.zoomed
                and (self.iconic or (win.get_window_rect(h) == self.rect and win.get_client_size(h) == self.size))
            ):
                self.changed = False
                return True
            time.sleep(0.05)
        return False


def run(hwnd):
    window = None
    code = 0
    try:
        if hasattr(user, "SetThreadDpiAwarenessContext"):
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        window = GameWindow(hwnd)
        window.resize()
        sys.stdout.write(json.dumps({"ok": True, "before": window.size}) + "\n")
        sys.stdout.flush()
        sys.stdin.buffer.read(1)
    except (OSError, RuntimeError, ValueError) as exc:
        code = 1
        if not isinstance(exc, BrokenPipeError):
            sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
            sys.stdout.flush()
    finally:
        if window and not window.restore():
            code = 2
    return code


if __name__ == "__main__":
    sys.exit(run(int(sys.argv[1])))
