# -*- coding: utf-8 -*-
"""3ds Max 렌더 진행 창 조작 (윈도우 전용): 취소 / 일시정지 / 재개 버튼 누르기.

버튼을 못 찾으면 ESC 키(취소)나 프로세스 일시 정지(일시정지)로 대신한다.
"""
import ctypes
import sys

import winshot

BM_CLICK = 0x00F5
WM_KEYDOWN, WM_KEYUP, VK_ESCAPE = 0x0100, 0x0101, 0x1B

LABELS = {
    "cancel": ("cancel", "취소"),
    "pause": ("pause", "일시 정지", "일시정지"),
    "resume": ("resume", "continue", "계속", "재개"),
}


def _children(hwnd):
    from ctypes import wintypes as wt
    user32 = ctypes.windll.user32
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, ctypes.c_void_p, wt.LPARAM)
    def cb(child, _lp):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(ctypes.c_void_p(child), cls, 64)
        n = user32.GetWindowTextLengthW(ctypes.c_void_p(child))
        txt = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(ctypes.c_void_p(child), txt, n + 1)
        out.append((child, cls.value, txt.value.replace("&", "").strip()))
        return True

    user32.EnumChildWindows(ctypes.c_void_p(hwnd), cb, 0)
    return out


def render_windows(pids):
    """(진행 창 목록, 프레임 버퍼 창 목록)"""
    prog, fb = [], []
    for hwnd, title, _rect in winshot.list_windows(set(pids)):
        kind = winshot.classify(title)
        if kind == "progress":
            prog.append(hwnd)
        elif kind == "fb":
            fb.append(hwnd)
    return prog, fb


def click(pids, what):
    """진행 창의 버튼 누르기. 결과: (성공, 설명, 찾은 버튼 이름들)"""
    if sys.platform != "win32":
        return False, "윈도우에서만 가능", []
    winshot._dpi_aware()
    prog, _fb = render_windows(pids)
    if not prog:
        return False, "렌더 진행 창을 찾지 못했어요", []
    seen = []
    user32 = ctypes.windll.user32
    for hwnd in prog:
        for child, cls, txt in _children(hwnd):
            if "button" not in cls.lower() or not txt:
                continue
            seen.append(txt)
            low = txt.lower()
            if any(low.startswith(k) for k in LABELS[what]):
                user32.PostMessageW(ctypes.c_void_p(child), BM_CLICK, 0, 0)
                return True, f"'{txt}' 버튼을 눌렀어요", seen
    return False, "버튼을 찾지 못했어요", seen


def press_escape(pids):
    """진행 창·프레임 버퍼에 ESC (Max·V-Ray 렌더 취소 키)"""
    if sys.platform != "win32":
        return False
    prog, fb = render_windows(pids)
    user32 = ctypes.windll.user32
    for hwnd in prog + fb:
        user32.PostMessageW(ctypes.c_void_p(hwnd), WM_KEYDOWN, VK_ESCAPE, 0)
        user32.PostMessageW(ctypes.c_void_p(hwnd), WM_KEYUP, VK_ESCAPE, 0)
    return bool(prog or fb)


def suspend(pids, on):
    """프로세스(와 자식 프로세스) 일시 정지 / 재개"""
    import psutil
    done = 0
    for pid in pids:
        try:
            p = psutil.Process(pid)
            procs = [p] + p.children(recursive=True)
            for q in (procs if on else reversed(procs)):
                (q.suspend if on else q.resume)()
            done += 1
        except psutil.Error:
            pass
    return done > 0


def dialog_state(pids):
    """렌더 진행 창 버튼으로 일시정지 상태 확인: 'paused' | 'running' | None(창 없음)"""
    if sys.platform != "win32":
        return None
    prog, _fb = render_windows(pids)
    if not prog:
        return None
    texts = [txt.lower() for hwnd in prog for child, cls, txt in _children(hwnd) if "button" in cls.lower() and txt]
    if any(t.startswith(k) for t in texts for k in LABELS["resume"]):
        return "paused"
    return "running"


def user_input_age():
    """마지막 마우스·키보드 입력 후 지난 초. 알 수 없으면 None."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as wt

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return None
    return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0
