# -*- coding: utf-8 -*-
"""SID Render Monitor - 공용 도우미 (프로세스 감시, 썸네일, 프레임 계산 등)"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import psutil
except ImportError:  # psutil 이 없으면 크래시/CPU 감시를 끈다
    psutil = None

try:
    from PIL import Image
except ImportError:
    Image = None

IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".bmp", ".exr"}
PIL_EXT = IMG_EXT - {".exr"}
THUMB_EXT = PIL_EXT | {".exr"}
VID_EXT = {".mov", ".mp4", ".avi", ".mkv", ".mxf"}


# ---------------------------------------------------------------- 경로 / 형식
def norm(p):
    return (p or "").replace("\\", "/")


def basename(p):
    return norm(p).rstrip("/").rsplit("/", 1)[-1]


def dirname(p):
    p = norm(p)
    return p.rsplit("/", 1)[0] if "/" in p else ""


def fmt_dur(sec):
    sec = int(max(0, sec or 0))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    if h:
        return f"{h}시간 {m}분"
    if m:
        return f"{m}분 {s}초"
    return f"{s}초"


# ---------------------------------------------------------------- 프레임 수 계산
def parse_pickup(s):
    """3ds Max 'Frames' 입력(예: '1,3,5-12')의 프레임 수."""
    total = 0
    for part in re.split(r"[,;\s]+", (s or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(-?\d+)-(-?\d+)", part)
        if m:
            total += abs(int(m[2]) - int(m[1])) + 1
        elif re.fullmatch(r"-?\d+", part):
            total += 1
    return total or None


def expected_frames(e):
    if e.get("expected") not in (None, -1, ""):
        return int(e["expected"])
    try:
        t = int(e.get("timetype", 0))
        nth = max(1, int(e.get("nth", 1) or 1))
        if t == 1:
            return 1
        if t == 2:
            return (int(e["aend"]) - int(e["astart"])) // nth + 1
        if t == 3:
            return (int(e["rend"]) - int(e["rstart"])) // nth + 1
        if t == 4:
            return parse_pickup(e.get("pickup", ""))
    except (KeyError, ValueError, TypeError):
        pass
    return None


def count_sequence_frames(outputs, since):
    """AE 이미지 시퀀스 출력('name_[#####].png')에서 렌더 시작 이후 생긴 파일 수."""
    total, tracked = 0, False
    for o in outputs:
        name = basename(o)
        m = re.search(r"\[#+\]", name)
        if not m:
            continue
        tracked = True
        prefix, suffix = name[: m.start()], name[m.end():].lower()
        try:
            for ent in os.scandir(dirname(o) or "."):
                n = ent.name
                if n.startswith(prefix) and n.lower().endswith(suffix) and ent.stat().st_mtime >= since:
                    total += 1
        except OSError:
            pass
    return total if tracked else None


# ---------------------------------------------------------------- 이미지
def newest_image(outputs, since):
    """출력 폴더에서 렌더 시작 이후 가장 최근에 생긴 이미지/영상 파일."""
    best = None
    seen = set()
    for o in outputs:
        d = dirname(o)
        if not d or d in seen or not os.path.isdir(d):
            continue
        seen.add(d)
        try:
            for ent in os.scandir(d):
                if not ent.is_file():
                    continue
                if os.path.splitext(ent.name)[1].lower() not in IMG_EXT | VID_EXT:
                    continue
                mt = ent.stat().st_mtime
                if mt >= since and (best is None or mt > best[0]):
                    best = (mt, ent.path)
        except OSError:
            pass
    return best[1] if best else None


def save_small(im, dest, fmt, target_kb):
    """WebP 는 target_kb 안으로 들어올 때까지 화질을 조금씩 낮춘다."""
    if fmt == "webp":
        q = 88
        while True:
            im.save(dest, "WEBP", quality=q, method=6)
            if not target_kb or dest.stat().st_size <= target_kb * 1024 or q <= 45:
                break
            q -= 8
        if target_kb and dest.stat().st_size > target_kb * 1024 * 1.3:  # 그래도 크면 해상도를 조금 줄임
            im = im.copy()
            im.thumbnail((int(im.width * 0.8), int(im.height * 0.8)), Image.LANCZOS)
            im.save(dest, "WEBP", quality=q, method=6)
    else:
        im.save(dest, "JPEG", quality=85, optimize=True)


def make_thumbnail(src, dest_dir, max_side=1280, fmt="jpeg", target_kb=None):
    """작은 썸네일(JPEG 또는 WebP)을 만든다. 실패하면 None."""
    src = Path(src)
    ext = src.suffix.lower()
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"thumb_{int(time.time() * 1000)}_{id(src) % 1000}.{'webp' if fmt == 'webp' else 'jpg'}"
    if ext in VID_EXT:
        return _video_thumb(src, dest, max_side)
    if Image is None or ext not in THUMB_EXT:
        return None
    try:
        if ext == ".exr":
            im = open_exr(src, max_side)
            if im is None:
                return None
            im.thumbnail((max_side, max_side), Image.LANCZOS)
            save_small(im, dest, fmt, target_kb)
            return str(dest)
        with Image.open(src) as im:
            im.draft("RGB", (max_side, max_side))  # JPEG 는 작게 디코드
            im.load()
            if im.mode in ("I;16", "I;16B", "I;16L", "I"):
                im = im.convert("I").point(lambda v: v * (1 / 256)).convert("L")
            if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (40, 40, 40))
                bg.paste(im, mask=im.split()[3])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.thumbnail((max_side, max_side), Image.LANCZOS)
            save_small(im, dest, fmt, target_kb)
        return str(dest)
    except Exception:
        return None


def open_exr(path, max_side=480):
    """EXR(V-Ray 출력)에서 RGB 채널만 읽어 sRGB 로 바꾼 작은 이미지. 실패하면 None.

    멀티채널 EXR 이어도 R·G·B 세 채널만 읽어 메모리를 적게 쓴다.
    """
    try:
        import Imath
        import numpy as np
        import OpenEXR
    except ImportError:
        return None
    f = OpenEXR.InputFile(str(path))
    try:
        hdr = f.header()
        dw = hdr["dataWindow"]
        w, h = dw.max.x - dw.min.x + 1, dw.max.y - dw.min.y + 1
        names = list(hdr["channels"].keys())
        pick = []
        for c in ("R", "G", "B"):
            if c in names:
                pick.append(c)
            else:  # 레이어 이름이 붙은 경우 (예: RGB_color.R)
                cand = [n for n in names if n.endswith("." + c)]
                pick.append(sorted(cand, key=len)[0] if cand else None)
        if None in pick:
            pick = [names[0]] * 3  # 흑백 등
        pt = Imath.PixelType(Imath.PixelType.HALF)
        step = max(1, max(w, h) // (max_side * 2))
        chans = []
        for c in pick:
            a = np.frombuffer(f.channel(c, pt), dtype=np.float16).reshape(h, w)[::step, ::step]
            chans.append(a.astype(np.float32))
    finally:
        f.close()
    x = np.clip(np.nan_to_num(np.stack(chans, -1)), 0, 1)
    x = np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)  # 선형 → sRGB
    return Image.fromarray((x * 255 + 0.5).astype(np.uint8), "RGB")


_FRAME_RE = {}


def frame_files(outputs, since, min_age=2.0):
    """출력 폴더에서 렌더 시작 이후 저장된 '본 이미지' 파일을 프레임 번호별로 찾는다.

    'shot_.exr' 로 설정하면 Max 는 shot_0012.exr, V-Ray 는 shot_.0012.exr 로 저장한다.
    렌더 엘리먼트(shot_.VRayDenoiser.0012.exr 등)는 제외한다. 결과: {프레임: 경로}
    """
    found, now = {}, time.time()
    for o in outputs:
        name = basename(o)
        stem, ext = os.path.splitext(name)
        d = dirname(o)
        if not d or not os.path.isdir(d):
            continue
        key = (stem.lower(), ext.lower())
        rx = _FRAME_RE.get(key)
        if rx is None:
            rx = _FRAME_RE[key] = re.compile(r"^" + re.escape(stem) + r"\.?(\d+)?" + re.escape(ext) + r"$", re.I)
        try:
            for ent in os.scandir(d):
                m = rx.match(ent.name)
                if not m:
                    continue
                st = ent.stat()
                if st.st_mtime < since or now - st.st_mtime < min_age:
                    continue
                fr = int(m[1]) if m[1] is not None else None
                found.setdefault(fr, ent.path)
        except OSError:
            pass
    return found


def _video_thumb(src, dest, max_side):
    ff = shutil.which("ffmpeg")
    if not ff:
        return None
    flags = 0x08000000 if sys.platform == "win32" else 0  # 콘솔 창 숨김
    try:
        subprocess.run(
            [ff, "-y", "-loglevel", "error", "-sseof", "-1", "-i", str(src),
             "-frames:v", "1", "-vf", f"scale='min({max_side},iw)':-2", str(dest)],
            timeout=60, creationflags=flags, check=False)
    except Exception:
        return None
    return str(dest) if dest.exists() else None


def sample_image(dest_dir):
    """--test 용 샘플 이미지."""
    if Image is None:
        return None
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    w, h = 640, 360
    im = Image.new("RGB", (w, h))
    px = im.load()
    for x in range(w):
        for y in range(h):
            px[x, y] = (int(255 * x / w), int(120 + 80 * y / h), 200)
    p = dest_dir / "sample_test.jpg"
    im.save(p, "JPEG", quality=85)
    return str(p)


# ---------------------------------------------------------------- 프로세스 / 시스템
class ProcWatch:
    """프로세스가 살아 있는지, CPU 를 얼마나 쓰는지(전체 대비 %) 확인."""

    def __init__(self, names):
        self.names = {n.lower() for n in names}
        self.procs = {}
        self.alive = True
        self.cpu = None
        self.ncpu = (psutil.cpu_count() or 1) if psutil else 1

    def sample(self):
        if psutil is None or not self.names:
            self.alive, self.cpu = True, None
            return
        seen = {}
        for p in psutil.process_iter(["name"]):
            if (p.info.get("name") or "").lower() in self.names:
                seen[p.pid] = self.procs.get(p.pid, p)
        total, fresh = 0.0, False
        for pid, p in seen.items():
            try:
                if pid not in self.procs:
                    p.cpu_percent(None)  # 첫 측정은 기준값만 잡음
                    fresh = True
                else:
                    total += p.cpu_percent(None)
            except psutil.Error:
                pass
        self.procs = seen
        self.alive = bool(seen)
        self.cpu = None if (fresh or not seen) else total / self.ncpu


_sleep_state = None


def prevent_sleep(active):
    """렌더 중에는 윈도우 절전 모드 진입을 막는다."""
    global _sleep_state
    if sys.platform != "win32" or active == _sleep_state:
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if active else 0))
    _sleep_state = active


def drive_root(p):
    p = norm(p)
    if re.match(r"^[A-Za-z]:", p):
        return p[:2].upper() + "/"
    if p.startswith("//"):  # 네트워크 경로 //server/share
        parts = p.split("/")
        return "/".join(parts[:4]) + "/" if len(parts) >= 4 else p
    d = dirname(p)
    while d and not os.path.isdir(d):
        d = dirname(d)
    return d or "/"


def disk_free_gb(path):
    try:
        return shutil.disk_usage(path).free / (1024 ** 3)
    except OSError:
        return None


def pid_alive(pid):
    if not pid or psutil is None:
        return False
    try:
        return psutil.pid_exists(int(pid))
    except Exception:
        return False


def decode_console(b):
    """aerender 출력은 윈도우 코드페이지(cp949)일 수 있다."""
    import locale
    for enc in ("utf-8", locale.getpreferredencoding(False) or "cp949", "cp949"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return b.decode("utf-8", "replace")


def pickup_list(s, limit=20000):
    """'1,3,5-12' → [1, 3, 5, 6, ..., 12]"""
    out = []
    for part in re.split(r"[,;\s]+", (s or "").strip()):
        m = re.fullmatch(r"(-?\d+)-(-?\d+)", part)
        if m:
            a, b = int(m[1]), int(m[2])
            step = 1 if b >= a else -1
            out += list(range(a, b + step, step))
        elif re.fullmatch(r"-?\d+", part):
            out.append(int(part))
        if len(out) >= limit:
            break
    return out[:limit]


VRAY_STAGES = [
    ("rendering image", "이미지 렌더링"), ("light cache", "라이트 캐시 계산"), ("irradiance", "이래디언스 맵 계산"),
    ("prepass", "사전 계산(Prepass)"), ("loading", "씬·텍스처 불러오기"), ("compiling", "지오메트리 준비"),
    ("denois", "디노이즈"), ("building", "준비 중"),
]
_VRAY_PCT = re.compile(r"\]\s*(?:\w+:\s*)?([A-Za-z][^:\]]{2,80}?)\.*:\s*(\d{1,3}(?:\.\d+)?)\s*%")


def vray_stage(path, since):
    """V-Ray 로그 마지막 부분에서 현재 단계와 퍼센트를 찾는다. 없으면 None."""
    try:
        st = os.stat(path)
        if st.st_mtime < since:
            return None
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - 8192))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        m = _VRAY_PCT.search(line)
        if m:
            raw = m[1].strip()
            name = next((ko for key, ko in VRAY_STAGES if key in raw.lower()), raw)
            return {"text": name, "pct": min(100.0, float(m[2])), "ts": st.st_mtime}
    return None


def log_tail(path, since, max_bytes=16384):
    """로그 파일 끝부분 (렌더 시작 이후에 바뀐 경우만)."""
    try:
        st = os.stat(path)
        if st.st_mtime < since:
            return ""
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - max_bytes))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


_ABORT = re.compile(r"abort|cancel|stopped by (the )?user|interrupted by user", re.I)
_ERROR = re.compile(r"\berror\b|out of memory|exception|failed", re.I)


def vray_end_reason(path, since, lines=40):
    """V-Ray 로그로 렌더가 끝난 이유 추정: ('user'|'error'|None, 근거 줄)"""
    tail = log_tail(path, since).splitlines()[-lines:]
    err = next((ln.strip() for ln in reversed(tail) if _ERROR.search(ln)), None)
    abort = next((ln.strip() for ln in reversed(tail) if _ABORT.search(ln)), None)
    if abort and not err:
        return "user", abort
    if err:
        return "error", err
    return None, ""
