# -*- coding: utf-8 -*-
"""3ds Max 시작 스크립트와 After Effects 패널을 알맞은 폴더에 복사한다."""
import filecmp
import os
import shutil
import sys
from pathlib import Path


def resource_dir():
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def max_startup_dirs():
    """%LOCALAPPDATA%\\Autodesk\\3dsMax\\<버전> - 64bit\\<언어>\\scripts\\startup"""
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Autodesk" / "3dsMax"
    out = []
    if base.is_dir():
        for ver in sorted(base.iterdir()):
            for lang in ver.iterdir() if ver.is_dir() else []:
                if (lang / "scripts").is_dir():
                    out.append((ver.name, lang / "scripts" / "startup"))
    return out


def ae_panel_dirs():
    roots = {os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")}
    out = []
    for r in filter(None, roots):
        for d in sorted(Path(r, "Adobe").glob("Adobe After Effects *")):
            if (d / "Support Files").is_dir():
                out.append((d.name, d / "Support Files" / "Scripts" / "ScriptUI Panels"))
    return out


# 3ds Max 시작 시 자동 실행할 스크립트
MAX_STARTUP = ("SID_RenderNotify.ms", "SID_Output.ms")
# 백그라운드 렌더(3dsmaxbatch)에서만 쓰는 스크립트 → 이전 버전이 시작 폴더에 복사했으면 지운다
MAX_NOT_STARTUP = ("SID_QueueScan.ms", "SID_QueueRender.ms")


def install(max_=True, ae=True):
    """결과: (줄 목록, AE 관리자 권한 필요 여부)"""
    res = resource_dir()
    lines, need_admin = [], False
    if max_:
        dirs = max_startup_dirs()
        if not dirs:
            lines.append("3ds Max: 사용자 폴더가 없어요. Max를 한 번 실행한 뒤 다시 설치해 주세요.")
        for ver, d in dirs:
            try:
                d.mkdir(parents=True, exist_ok=True)
                for name in MAX_STARTUP:
                    shutil.copy2(res / "max" / name, d / name)
                for name in MAX_NOT_STARTUP:  # 대기열 스크립트는 3dsmaxbatch 전용 (시작 폴더에 있으면 안 됨)
                    (d / name).unlink(missing_ok=True)
                lines.append(f"3ds Max {ver}: 설치됨")
            except OSError as e:
                lines.append(f"3ds Max {ver}: 실패 ({e})")
    if ae:
        dirs = ae_panel_dirs()
        if not dirs:
            lines.append("After Effects: 설치된 버전을 찾지 못했어요.")
        for ver, d in dirs:
            try:
                d.mkdir(parents=True, exist_ok=True)
                for f in (res / "ae").glob("*.jsx"):
                    t = d / f.name
                    if t.exists() and filecmp.cmp(f, t, shallow=False):
                        continue  # 이미 같은 파일 (관리자 권한 불필요)
                    shutil.copy2(f, t)
                lines.append(f"{ver}: 설치됨")
            except PermissionError:
                need_admin = True
                lines.append(f"{ver}: 관리자 권한이 필요해요")
            except OSError as e:
                lines.append(f"{ver}: 실패 ({e})")
    return lines, need_admin


def elevate(args):
    """같은 프로그램을 관리자 권한으로 다시 실행 (UAC 창이 뜬다)."""
    if sys.platform != "win32":
        return False
    import ctypes
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, " ".join(args)
    else:
        exe, params = sys.executable, " ".join([f'"{Path(sys.argv[0]).resolve()}"'] + args)
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 0) > 32
