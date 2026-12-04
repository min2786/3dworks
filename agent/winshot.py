# -*- coding: utf-8 -*-
"""렌더 창만 캡처 (윈도우 전용).

3ds Max 프로세스의 창 중에서
  - 프레임 버퍼: V-Ray 프레임 버퍼(VFB) 또는 Max 프레임 버퍼 (지금 렌더 중인 이미지)
  - 진행 창: Max 'Rendering' 진행률 창 (게이지)
을 찾아 화면에 보이는 그대로 찍고(화면 복사), 한 장으로 합친다.

3ds Max 에는 어떤 메시지도 보내지 않는다.
  - 예전에는 PrintWindow 로 가려진 창도 찍었는데, 이건 Max 에게 창을 다시 그려 달라고 요청하는 방식이라
    큰 해상도(3000px 이상) 렌더에서 Max 가 한참 멈췄다 (취소 반응이 늦고, 렌더 끝나고 디노이즈 전에 멈춤).
  - 창 제목도 InternalGetWindowText 로 읽어 Max 가 바빠도 기다리지 않는다.
  - 그래서 렌더 창이 다른 창에 가려져 있거나 화면 밖에 있으면 그 창은 찍지 않는다.
"""
import ctypes
import re
import sys

from PIL import Image, ImageGrab

if sys.platform == "win32":
    from ctypes import wintypes as wt

    user32 = ctypes.windll.user32
    HANDLE = ctypes.c_void_p
    user32.IsWindowVisible.argtypes = [HANDLE]
    user32.IsIconic.argtypes = [HANDLE]
    user32.InternalGetWindowText.argtypes = [HANDLE, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [HANDLE, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowRect.argtypes = [HANDLE, ctypes.POINTER(wt.RECT)]
    user32.GetWindow.restype = HANDLE
    user32.GetWindow.argtypes = [HANDLE, ctypes.c_uint]
    user32.GetWindowLongW.argtypes = [HANDLE, ctypes.c_int]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]

GW_HWNDPREV = 3
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9


def window_text(hwnd):
    """창 제목. 다른 프로세스에 메시지를 보내지 않아서 그 프로그램이 바빠도 바로 돌아온다."""
    buf = ctypes.create_unicode_buffer(512)
    user32.InternalGetWindowText(hwnd, buf, 512)
    return buf.value


_dpi_done = False


def _dpi_aware():
    global _dpi_done
    if _dpi_done:
        return
    _dpi_done = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def list_windows(pids):
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, HANDLE, wt.LPARAM)
    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append((hwnd, window_text(hwnd), (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumWindows(cb, 0)
    return out


def classify(title):
    t = title.strip().lower()
    if not t or "autodesk 3ds max" in t:
        return None
    if "frame buffer" in t or "vfb" in t or re.search(r",\s*frame\s*\d+", t):
        return "fb"
    if t in ("rendering", "렌더링") or t.startswith("rendering") or t.startswith("렌더링"):
        return "progress"
    return None


def _rect(hwnd):
    """눈에 보이는 창 영역. 윈도우 10·11 의 투명 테두리(최대화하면 화면 밖으로 8px 나감)를 뺀다."""
    r = wt.RECT()
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(HANDLE(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                                       ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cloaked(hwnd):
    """다른 가상 데스크톱이나 숨겨진 UWP 창처럼 보이지 않는 창인지."""
    try:
        v = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(HANDLE(hwnd), DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
        return v.value != 0
    except Exception:
        return False


def _on_screen(rect):
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)  # 가상 화면 (모든 모니터)
    w, h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    return rect[0] >= x and rect[1] >= y and rect[2] <= x + w and rect[3] <= y + h


def visible_unobscured(hwnd, rect):
    """창이 화면 안에 있고 위에 다른 창이 겹쳐 있지 않은지 (z 순서로 판단, 메시지 없음)."""
    if not _on_screen(rect):
        return False
    h = user32.GetWindow(hwnd, GW_HWNDPREV)
    n = 0
    while h and n < 2000:
        n += 1
        if user32.IsWindowVisible(h) and not user32.IsIconic(h) and not _cloaked(h) \
                and not (user32.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TRANSPARENT):
            o = _rect(h)
            if o[2] - o[0] > 1 and o[3] - o[1] > 1 and \
                    o[0] < rect[2] and o[2] > rect[0] and o[1] < rect[3] and o[3] > rect[1]:
                return False
        h = user32.GetWindow(h, GW_HWNDPREV)
    return True


def capture(hwnd, rect):
    """화면에 보이는 창 영역을 그대로 복사. 가려졌거나 화면 밖이면 None (Max 는 건드리지 않음)."""
    rect = _rect(hwnd)
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    if w < 60 or h < 40:
        return None
    if not visible_unobscured(hwnd, rect):
        return None
    try:
        im = ImageGrab.grab(bbox=rect, all_screens=True)
    except Exception:
        return None
    if max(hi for _lo, hi in im.getextrema()) <= 8:  # 검은 화면 (잠금 화면 등)
        return None
    return im


def _fit(im, box_w, box_h):
    im = im.copy()
    im.thumbnail((box_w, box_h), Image.LANCZOS)
    return im


def render_windows_shot(pids, size=(1600, 900)):
    """렌더 창(프레임 버퍼 + 진행 창)을 한 장으로. 못 찾으면 None."""
    if sys.platform != "win32" or not pids:
        return None
    _dpi_aware()
    best = {}
    for hwnd, title, rect in list_windows(set(pids)):
        kind = classify(title)
        if not kind:
            continue
        area = (rect[2] - rect[0]) * (rect[3] - rect[1])
        if kind not in best or area > best[kind][0]:
            best[kind] = (area, hwnd, rect)
    shots = {k: capture(v[1], v[2]) for k, v in best.items()}
    shots = {k: v for k, v in shots.items() if v is not None}
    if not shots:
        return None
    W, H = size
    canvas = Image.new("RGB", (W, H), (30, 30, 30))
    fb, prog = shots.get("fb"), shots.get("progress")
    if fb and prog:
        left = _fit(fb, int(W * 0.64), H - 40)
        right = _fit(prog, W - left.width - 60, H - 40)
        canvas.paste(left, (20, (H - left.height) // 2))
        canvas.paste(right, (left.width + 40, (H - right.height) // 2))
    else:
        one = _fit(fb or prog, W - 40, H - 40)
        canvas.paste(one, ((W - one.width) // 2, (H - one.height) // 2))
    return canvas
