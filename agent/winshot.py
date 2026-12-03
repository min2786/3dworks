# -*- coding: utf-8 -*-
"""렌더 창만 캡처 (윈도우 전용).

3ds Max 프로세스의 창 중에서
  - 프레임 버퍼: V-Ray 프레임 버퍼(VFB) 또는 Max 프레임 버퍼 (지금 렌더 중인 이미지)
  - 진행 창: Max 'Rendering' 진행률 창 (게이지)
을 찾아 다른 창에 가려져 있어도 그 창 내용만 캡처(PrintWindow)하고, 한 장으로 합친다.
"""
import ctypes
import re
import sys

from PIL import Image, ImageGrab

if sys.platform == "win32":
    from ctypes import wintypes as wt

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    HANDLE = ctypes.c_void_p
    user32.GetWindowDC.restype = HANDLE
    user32.GetWindowDC.argtypes = [HANDLE]
    user32.ReleaseDC.argtypes = [HANDLE, HANDLE]
    user32.PrintWindow.argtypes = [HANDLE, HANDLE, ctypes.c_uint]
    user32.IsWindowVisible.argtypes = [HANDLE]
    user32.IsIconic.argtypes = [HANDLE]
    user32.GetWindowTextLengthW.argtypes = [HANDLE]
    user32.GetWindowTextW.argtypes = [HANDLE, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [HANDLE, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowRect.argtypes = [HANDLE, ctypes.POINTER(wt.RECT)]
    gdi32.CreateCompatibleDC.restype = HANDLE
    gdi32.CreateCompatibleDC.argtypes = [HANDLE]
    gdi32.CreateCompatibleBitmap.restype = HANDLE
    gdi32.CreateCompatibleBitmap.argtypes = [HANDLE, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = HANDLE
    gdi32.SelectObject.argtypes = [HANDLE, HANDLE]
    gdi32.DeleteObject.argtypes = [HANDLE]
    gdi32.DeleteDC.argtypes = [HANDLE]
    gdi32.GetDIBits.argtypes = [HANDLE, HANDLE, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_uint]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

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
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append((hwnd, buf.value, (r.left, r.top, r.right, r.bottom)))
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


def capture(hwnd, rect):
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    if w < 60 or h < 40:
        return None
    hdc = user32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        ok = user32.PrintWindow(hwnd, mdc, 2)  # PW_RENDERFULLCONTENT: 가려진 창도 캡처
        bi = BITMAPINFOHEADER()
        bi.biSize, bi.biWidth, bi.biHeight = ctypes.sizeof(BITMAPINFOHEADER), w, -h
        bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        im = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    finally:
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, hdc)
    if not ok or max(hi for _lo, hi in im.getextrema()) <= 8:  # 검은 화면이면 화면 영역 캡처로 대신
        try:
            im = ImageGrab.grab(bbox=rect, all_screens=True)
        except Exception:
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
