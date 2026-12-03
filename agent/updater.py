# -*- coding: utf-8 -*-
"""자동 업데이트: GitHub 릴리스(agent-v*)에서 새 설치 파일을 찾아 내려받고 설치한다."""
import hashlib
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


def download(info, dest_dir, progress=None):
    """progress(받은 바이트, 전체 바이트) 를 주기적으로 호출한다."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"SIDRenderMonitor-Setup-{info['version']}.exe"
    h = hashlib.sha256()
    tmp = dest.with_suffix(".part")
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
    if info.get("sha_url"):
        expected = requests.get(info["sha_url"], timeout=20).text.split()[0].strip().lower()
        if expected != h.hexdigest():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("내려받은 파일의 해시가 맞지 않아요 (손상 또는 변조)")
    tmp.replace(dest)
    return dest


def run_installer(path):
    """설치 프로그램을 조용히 실행한다. 설치가 끝나면 설치 프로그램이 앱을 다시 실행한다."""
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/SP-"],
                     close_fds=True, creationflags=flags)
