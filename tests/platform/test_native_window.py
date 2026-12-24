"""The real window on real Windows: AP is opened and the mouse is moved, as a person would.

It runs on the GitHub Windows runner. ``AP_WINDOW_SHOTS`` is a folder for pictures of it.
"""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("needs Windows", allow_module_level=True)
if not os.environ.get("CI"):
    pytest.skip("moves the mouse: only on the build machine", allow_module_level=True)

from ctypes import wintypes  # noqa: E402

from ap.app.window import MIN_SIZE  # noqa: E402

user32 = ctypes.WinDLL("user32")
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
WS_CAPTION, WS_THICKFRAME, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00010000
DOWN, UP = 0x0002, 0x0004
VK_LWIN, VK_LEFT = 0x5B, 0x25


def wait_for(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return bool(check())


def outer(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def inner(hwnd):
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(r))
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, p.x + r.right, p.y + r.bottom


def work_area():
    r = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


def click(x, y, times=1):
    user32.SetCursorPos(x, y)
    time.sleep(0.2)
    for _ in range(times):
        user32.mouse_event(DOWN, 0, 0, 0, 0)
        user32.mouse_event(UP, 0, 0, 0, 0)
        time.sleep(0.06)


def drag(x, y, to_x, to_y, steps=25):
    user32.SetCursorPos(x, y)
    time.sleep(0.2)
    user32.mouse_event(DOWN, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        user32.SetCursorPos(x + (to_x - x) * i // steps, y + (to_y - y) * i // steps)
        user32.mouse_event(0x0001, 0, 0, 0, 0)
        time.sleep(0.03)
    time.sleep(0.4)
    user32.mouse_event(UP, 0, 0, 0, 0)
    time.sleep(0.6)


def shot(name):
    folder = os.environ.get("AP_WINDOW_SHOTS")
    if not folder:
        return
    out = Path(folder) / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
        "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
        "[System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location,"
        "[System.Drawing.Point]::Empty,$b.Size);"
        f"$i.Save('{out}')"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], timeout=60, check=False)


@pytest.fixture(scope="module")
def hwnd(tmp_path_factory):
    local = tmp_path_factory.mktemp("local")
    env = {**os.environ, "LOCALAPPDATA": str(local)}
    app = subprocess.Popen([sys.executable, "-m", "ap", "--demo"], env=env)
    found = []
    enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def look(h, _):
        pid, title = wintypes.DWORD(), ctypes.create_unicode_buffer(50)
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        user32.GetWindowTextW(h, title, 50)
        if title.value == "AP" and user32.IsWindowVisible(h):
            found.append(h)
        return True

    try:
        assert wait_for(lambda: user32.EnumWindows(enum(look), 0) and found, 60), "no window"
        time.sleep(12)  # WebView2 starts and the page draws itself
        user32.ShowWindow(found[0], 9)
        user32.SetForegroundWindow(found[0])
        user32.MoveWindow(found[0], 40, 60, 900, 600, True)
        time.sleep(1)
        shot("1-window")
        yield found[0]
        for log in local.rglob("*.log"):
            if "AP" in log.parts and "logs" in log.parts:
                print(log.name, log.read_text(encoding="utf-8", errors="replace")[-3000:])
    finally:
        app.kill()


def tell(hwnd, name):
    """What is under the mouse, for the build's log: its pictures cannot always be fetched."""
    x, y = grip(hwnd)
    user32.SetCursorPos(x, y)
    time.sleep(0.5)
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    print(f"\n{name}: window {outer(hwnd)} page {inner(hwnd)} dpi {user32.GetDpiForWindow(hwnd)}"
          f" mouse {(x, y)} in front {user32.GetForegroundWindow() == hwnd}")
    at, title = user32.WindowFromPoint(wintypes.POINT(x, y)), ctypes.create_unicode_buffer(80)
    while at:
        user32.GetClassNameW(at, title, 80)
        print("  under it:", title.value, "hit test", user32.SendMessageW(at, 0x84, 0, y << 16 | x))
        at = user32.GetParent(at)
    left, top, right, _ = inner(hwnd)
    script = (
        "Add-Type -AssemblyName System.Drawing;"
        f"$i=New-Object System.Drawing.Bitmap {right - left},300;"
        f"[System.Drawing.Graphics]::FromImage($i).CopyFromScreen({left},{top},0,0,$i.Size);"
        "$m=New-Object System.IO.MemoryStream;"
        "$i.Save($m,[System.Drawing.Imaging.ImageFormat]::Jpeg);"
        "'PICTURE '+[Convert]::ToBase64String($m.ToArray())"
    )
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], timeout=60,
                          check=False, capture_output=True, text=True)
    print(done.stdout.strip() or done.stderr[-500:])


def grip(hwnd):
    """A point on the title bar with no control under it: between Made-Up Data and the search
    (Undo does not drag, also when it is grey)."""
    left, top, _right, _bottom = inner(hwnd)
    scale = user32.GetDpiForWindow(hwnd) / 96
    return left + int(485 * scale), top + int(20 * scale)


def test_it_is_an_ordinary_window_with_the_page_at_the_top(hwnd):
    style = user32.GetWindowLongW(hwnd, -16)
    for bit in (WS_CAPTION, WS_THICKFRAME, WS_MAXIMIZEBOX):
        assert style & bit == bit
    assert inner(hwnd)[1] == outer(hwnd)[1]


def test_double_click_maximizes_beside_the_taskbar_and_goes_back(hwnd):
    click(*grip(hwnd), times=2)
    if not wait_for(lambda: user32.IsZoomed(hwnd)):
        tell(hwnd, "a double click did nothing")
        raise AssertionError("Windows did not maximize it")
    time.sleep(1)
    shot("2-maximized")
    assert inner(hwnd) == work_area()
    click(*grip(hwnd), times=2)
    assert wait_for(lambda: not user32.IsZoomed(hwnd))


def test_dragging_moves_it_and_the_top_of_the_screen_maximizes_it(hwnd):
    before = outer(hwnd)
    x, y = grip(hwnd)
    drag(x, y, x + 60, y + 40)
    after = outer(hwnd)
    assert (after[0] - before[0], after[1] - before[1]) == (60, 40)
    x, y = grip(hwnd)
    drag(x, y, x + 50, 0)
    assert wait_for(lambda: user32.IsZoomed(hwnd)), "Windows did not maximize it"
    time.sleep(1)
    x, y = grip(hwnd)
    drag(x, y, x + 100, y + 150)  # and dragging it away makes it small again
    assert wait_for(lambda: not user32.IsZoomed(hwnd))


def test_the_top_edge_makes_it_taller(hwnd):
    user32.MoveWindow(hwnd, 60, 200, 1120, 720, True)
    time.sleep(1)
    before = outer(hwnd)
    x, _y = grip(hwnd)
    top = inner(hwnd)[1] + 1
    user32.SetCursorPos(x, top)
    time.sleep(0.3)
    user32.mouse_event(DOWN, 0, 0, 0, 0)
    time.sleep(0.8)  # the page asks Python, Python asks Windows
    for i in range(1, 21):
        user32.SetCursorPos(x, top - 4 * i)
        time.sleep(0.03)
    user32.mouse_event(UP, 0, 0, 0, 0)
    time.sleep(0.6)
    after = outer(hwnd)
    assert abs(after[1] - before[1] + 80) < 12 and after[3] == before[3], (before, after)


def test_windows_and_an_arrow_put_it_on_half_the_screen(hwnd):
    user32.SetForegroundWindow(hwnd)
    for key, flag in ((VK_LWIN, 0), (VK_LEFT, 0), (VK_LEFT, 2), (VK_LWIN, 2)):
        user32.keybd_event(key, 0, flag, 0)
        time.sleep(0.05)
    left, top, right, bottom = work_area()
    scale = user32.GetDpiForWindow(hwnd) / 96
    width = max((right - left) // 2, int(MIN_SIZE[0] * scale))  # it never gets narrower than that

    def there():
        x, y, x2, y2 = inner(hwnd)
        return (abs(x - left) < 10 and y == top and abs(x2 - x - width) < 24
                and abs(y2 - bottom) < 24)

    ok = wait_for(there)
    shot("3-half")
    assert ok, inner(hwnd)


def test_the_close_button_ends_ap(hwnd):
    """Not only its window: AP running on unseen would keep the next start from opening."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x00100000, False, pid.value)  # only to wait for its end
    assert process
    scale = user32.GetDpiForWindow(hwnd) / 96
    _left, top, right, _bottom = inner(hwnd)
    click(int(right - 20 * scale), int(top + 20 * scale))
    assert wait_for(lambda: not user32.IsWindow(hwnd)), "the window is still there"
    assert kernel32.WaitForSingleObject(process, 20_000) == 0, "AP is still running"
