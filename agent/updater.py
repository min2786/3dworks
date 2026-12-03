# -*- coding: utf-8 -*-
"""자동 업데이트: GitHub 릴리스(agent-v*)에서 새 설치 파일을 찾아 내려받고 설치한다."""
import hashlib
import time
import os
import logging
import re
import subprocess
import sys
from pathlib import Path

import requests

from version import VERSION

log = logging.getLogger("sidrm.update")
REPO = "min2786/3dworks"
TAG_PREFIX = "agent-v"
ASSET = "SIDRenderMonitor-Setup.exe"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


def latest():
    """가장 최신 에이전트 릴리스 정보. 없으면 None."""
    r = requests.get(f"https://api.github.com/repos/{REPO}/releases", params={"per_page": 20}, timeout=20,
                     headers={"accept": "application/vnd.github+json", "user-agent": f"SIDRenderMonitor/{VERSION}"})
    r.raise_for_status()
    best = None
    for rel in r.json():
        tag = rel.get("tag_name", "")
        if rel.get("draft") or rel.get("prerelease") or not tag.startswith(TAG_PREFIX):
            continue
        assets = {a["name"]: a for a in rel.get("assets", [])}
        if ASSET not in assets:
            continue
        info = {"version": tag[len(TAG_PREFIX):], "url": assets[ASSET]["browser_download_url"],
                "size": assets[ASSET]["size"],
                "sha_url": (assets.get(ASSET + ".sha256") or {}).get("browser_download_url"),
                "notes": (rel.get("body") or "").strip(), "page": rel.get("html_url", "")}
        if best is None or vtuple(info["version"]) > vtuple(best["version"]):
            best = info
    return best


def is_newer(info):
    return bool(info) and vtuple(info["version"]) > vtuple(VERSION)


def short_notes(info, lines=5):
    out = [ln.strip("-* ").strip() for ln in info.get("notes", "").splitlines() if ln.strip() and not ln.startswith("#")]
    return "\n".join(f"- {ln}" for ln in out[:lines])


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cleanup(dest_dir, keep):
    """이전에 받아 둔 설치 파일 정리 (실행 중이거나 잠긴 파일은 그냥 둔다)."""
    for p in Path(dest_dir).glob("SIDRenderMonitor-Setup-*"):
        if p.name != keep.name:
            try:
                p.unlink()
            except OSError:
                pass


def download(info, dest_dir, progress=None):
    """progress(받은 바이트, 전체 바이트) 를 주기적으로 호출한다."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"SIDRenderMonitor-Setup-{info['version']}.exe"
    expected = None
    if info.get("sha_url"):
        expected = requests.get(info["sha_url"], timeout=20).text.split()[0].strip().lower()
    # 이미 받아 둔 같은 파일이 있으면 다시 받지 않는다 (자동 업데이트가 먼저 받은 경우 등)
    if dest.exists() and expected:
        try:
            if _sha256(dest) == expected:
                return dest
        except OSError:
            pass
    h = hashlib.sha256()
    tmp = dest_dir / f"SIDRenderMonitor-Setup-{info['version']}-{os.getpid()}-{int(time.time())}.part"
    with requests.get(info["url"], stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or info.get("size") or 0)
        got = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
    if info.get("size") and tmp.stat().st_size != info["size"]:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("내려받은 파일 크기가 맞지 않아요")
    if expected and expected != h.hexdigest():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("내려받은 파일의 해시가 맞지 않아요 (손상 또는 변조)")
    # 백신 검사나 이미 실행 중인 설치 파일 때문에 이름 바꾸기가 잠깐 막힐 수 있다 → 잠시 재시도 후 다른 이름으로
    for _ in range(10):
        try:
            tmp.replace(dest)
            _cleanup(dest_dir, dest)
            return dest
        except PermissionError:
            time.sleep(0.5)
    alt = dest_dir / f"SIDRenderMonitor-Setup-{info['version']}-{int(time.time())}.exe"
    for _ in range(10):
        try:
            tmp.replace(alt)
            return alt
        except PermissionError:
            time.sleep(0.5)
    raise RuntimeError("설치 파일을 준비하지 못했어요. 이미 업데이트가 진행 중일 수 있어요. 잠시 뒤 다시 시도해 주세요.")


def recheck():
    """'지금 업데이트'를 누른 순간 최신 버전을 다시 확인한다.

    예전에 확인해 둔 정보로 받으면 그사이 새 버전이 나왔을 때 지난 버전을 받게 된다.
    더 새 버전이 없으면 None.
    """
    info = latest()
    return info if is_newer(info) else None


class InstallLock:
    """트레이와 설정 창이 동시에 업데이트하지 않도록 막는 잠금 (10분 지나면 무효)."""

    def __init__(self, dest_dir):
        self.path = Path(dest_dir) / "installing.lock"

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - self.path.stat().st_mtime > 600:
                self.path.unlink()
        except OSError:
            pass
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            return False

    def release(self):
        try:
            self.path.unlink()
        except OSError:
            pass


def run_installer(path):
    """설치 프로그램을 조용히 실행한다. 설치가 끝나면 설치 프로그램이 앱을 다시 실행한다."""
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/SP-"],
                     close_fds=True, creationflags=flags)
