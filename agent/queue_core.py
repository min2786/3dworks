# -*- coding: utf-8 -*-
"""렌더링 대기열: 데이터(queue.json) + 실행 엔진.

- 파일(.max)을 등록하면 백그라운드(3dsmaxbatch)로 씬을 열어 사전 점검(카메라·프레임·출력·누락 파일)을 한다.
- 파일 아래 카메라마다 렌더링 작업(task)이 생기고, 체크된 작업을 우선순위대로 하나씩 백그라운드 렌더링한다.
- 렌더링은 항상 '최신 저장본'(등록한 경로의 현재 파일)으로 한다.
- 문제가 생기면 정책에 따라 건너뛰거나 한 번 더 시도한 뒤 다음 순서로 넘어간다.
"""
import glob
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

log = logging.getLogger("sidrm.queue")

EXISTS = {"backup": "백업 후 새로", "skip": "기존 프레임 건너뛰기", "overwrite": "덮어쓰기"}
ON_FAIL = {"skip": "건너뛰고 다음", "retry": "1번 더 시도 후 건너뛰기", "stop": "대기열 멈춤"}
STATUS = {"waiting": "대기", "rendering": "렌더링 중", "done": "완료", "failed": "실패", "skipped": "건너뜀",
          "stopped": "중지됨", "off": "제외"}
SCAN = {"pending": "로드 대기", "scanning": "로드 중…", "done": "로드 완료", "failed": "로드 실패"}


def fmt_dur(sec):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}시간 {m}분" if h else f"{m}분 {s}초" if m else f"{s}초"


def new_id(prefix):
    return prefix + uuid.uuid4().hex[:8]


def default_queue():
    return {"version": 0, "running": False, "paused": False,
            "schedule": {"mode": "now", "start": "19:00", "end": "09:00"},
            "defaults": {"exists": "backup", "on_fail": "skip"}, "files": []}


# ---------------------------------------------------------------- 파일 잠금 (대기열 창과 에이전트가 같이 씀)
class Locked:
    def __init__(self, path, timeout=5):
        self.lock = str(path) + ".lock"
        self.timeout = timeout

    def __enter__(self):
        end = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lock) > 15:  # 비정상 종료로 남은 잠금
                        os.unlink(self.lock)
                        continue
                except OSError:
                    pass
                if time.time() > end:
                    raise TimeoutError("대기열 파일이 잠겨 있어요")
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            os.unlink(self.lock)
        except OSError:
            pass


class QueueStore:
    def __init__(self, app_dir):
        self.path = Path(app_dir) / "queue.json"

    def load(self):
        try:
            q = json.loads(self.path.read_text(encoding="utf-8"))
            base = default_queue()
            base.update(q)
            return base
        except (OSError, ValueError):
            return default_queue()

    def save(self, q):
        q["version"] = int(q.get("version", 0)) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def log(self, level, text):
        """대기열 기록 (대기열 창의 '로그'에 표시). level: info|ok|warn|error"""
        def fn(q):
            q["log"] = (q.get("log", []) + [{"ts": time.time(), "level": level, "text": text}])[-300:]
            return q
        try:
            self.edit(fn)
        except Exception:
            pass

    def edit(self, fn):
        """잠근 상태에서 읽고 → fn(q) 로 고치고 → 저장. fn 의 반환값을 돌려준다."""
        with Locked(self.path):
            q = self.load()
            res = fn(q)
            self.save(q)
            return res


# ---------------------------------------------------------------- 도우미
def find_task(q, task_id):
    for f in q["files"]:
        for t in f.get("tasks", []):
            if t["id"] == task_id:
                return f, t
    return None, None


def ordered_tasks(q):
    """우선순위 순서대로 (파일 순서 → 파일 안의 카메라 순서)"""
    for f in sorted(q["files"], key=lambda x: x.get("order", 0)):
        for t in f.get("tasks", []):
            yield f, t


def add_files(q, paths):
    have = {os.path.normcase(f["path"]) for f in q["files"]}
    n = max([f.get("order", 0) for f in q["files"]] + [0])
    added = 0
    for p in paths:
        if os.path.normcase(p) in have:
            continue
        n += 1
        added += 1
        q["files"].append({"id": new_id("f"), "path": p, "order": n, "scan": {"status": "pending"}, "tasks": []})
    return added


def move_file(q, file_id, delta):
    files = sorted(q["files"], key=lambda x: x.get("order", 0))
    i = next((k for k, f in enumerate(files) if f["id"] == file_id), None)
    if i is None:
        return
    j = max(0, min(len(files) - 1, i + delta))
    files.insert(j, files.pop(i))
    for k, f in enumerate(files, 1):
        f["order"] = k


def parse_frames(spec, scan):
    """'0-240', '0-240/2', '1,5,10-20' 또는 '' (씬 설정) → 프레임 번호 목록"""
    spec = (spec or "").strip()
    if not spec:
        fr = (scan or {}).get("frames") or {}
        t = fr.get("type")
        if t == 1:
            return [fr.get("current", 0)]
        if t == 4 and fr.get("pickup"):
            spec = fr["pickup"]
        else:
            a, b = (fr.get("start", 0), fr.get("end", 0)) if t == 3 else (fr.get("astart", 0), fr.get("aend", 0))
            return list(range(int(a), int(b) + 1, max(1, int(fr.get("nth", 1) or 1))))
    m = re.fullmatch(r"(-?\d+)\s*-\s*(-?\d+)\s*/\s*(\d+)", spec)
    if m:
        return list(range(int(m[1]), int(m[2]) + 1, max(1, int(m[3]))))
    out = []
    for part in re.split(r"[,\s]+", spec):
        m = re.fullmatch(r"(-?\d+)-(-?\d+)", part)
        if m:
            out += list(range(int(m[1]), int(m[2]) + 1))
        elif re.fullmatch(r"-?\d+", part):
            out.append(int(part))
    return out[:100000]


def frames_label(spec, scan):
    fr = parse_frames(spec, scan)
    if not fr:
        return "?"
    if len(fr) == 1:
        return f"{fr[0]} (1장)"
    return f"{fr[0]}~{fr[-1]} ({len(fr)}장)" + ("" if spec else " · 씬 설정")


def project_dir(scene):
    """씬이 프로젝트\\scenes\\ 같은 하위 폴더면 한 단계 위를 프로젝트로 본다 (SID 출력 규칙과 같음)."""
    d = Path(scene).parent
    if d.name.lower() in ("scenes", "scene", "max", "3dsmax", "3d", "maxfiles", "maxfile"):
        d = d.parent
    return d


def auto_output(scene, camera):
    """SID 출력 규칙: 프로젝트\\render\\파일이름_카메라\\파일이름_카메라_"""
    name = Path(scene).stem + (f"_{camera}" if camera else "")
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return str(project_dir(scene) / "render" / name / (name + "_.exr"))


def find_maxbatch(preferred=""):
    if preferred and os.path.exists(preferred):
        return preferred
    roots = {os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", r"C:\Program Files")}
    found = []
    for r in roots:
        found += glob.glob(os.path.join(r, "Autodesk", "3ds Max *", "3dsmaxbatch.exe"))
    found.sort(key=lambda p: re.findall(r"\d{4}", p)[-1] if re.findall(r"\d{4}", p) else "")
    return found[-1] if found else ""


def in_window(schedule, now=None):
    if (schedule or {}).get("mode") != "window":
        return True
    t = time.localtime(now or time.time())
    cur = t.tm_hour * 60 + t.tm_min
    try:
        sh, sm = map(int, schedule.get("start", "19:00").split(":"))
        eh, em = map(int, schedule.get("end", "09:00").split(":"))
    except ValueError:
        return True
    s, e = sh * 60 + sm, eh * 60 + em
    return (s <= cur < e) if s < e else (cur >= s or cur < e)  # 자정을 넘는 시간대


def check_summary(scan):
    """사전 점검 결과 한 줄 + 경고 목록"""
    if scan and scan.get("status") == "failed":
        return "❌ 로드 실패: " + (scan.get("error") or "")[:120], [scan.get("error") or "로드 실패"]
    if not scan or scan.get("status") != "done":
        return SCAN.get((scan or {}).get("status"), ""), []
    warn = list(scan.get("warnings", []))
    if scan.get("missing"):
        warn.insert(0, f"누락 파일 {len(scan['missing'])}개: " + ", ".join(Path(m).name for m in scan["missing"][:3])
                    + (" …" if len(scan["missing"]) > 3 else ""))
    if not scan.get("cameras"):
        warn.append("카메라가 없어요 (현재 뷰로 렌더링)")
    return ("✅ 로드 완료" if not warn else f"⚠️ {warn[0]}"), warn


# ---------------------------------------------------------------- 실행 엔진 (에이전트 안에서 돌아감)
class QueueRunner:
    def __init__(self, monitor, app_dir, resource_dir):
        self.m = monitor
        self.store = QueueStore(app_dir)
        self.res = Path(resource_dir)
        self.proc = None          # 렌더링 중인 3dsmaxbatch
        self.cur = None           # (file_id, task_id, job_id, 시작 시각)
        self.scan_proc = None
        self.scan_cur = None      # (file_id, 결과 파일, 시작 시각)
        self._last = 0.0
        self._sig = None
        self.batch_exe = ""
        self.recover()

    def recover(self):
        """에이전트가 꺼졌다 켜지면 하다 만 작업은 처음부터 다시 (점검 중이던 파일은 다시 점검)."""
        def fix(q):
            for f in q["files"]:
                if f["scan"].get("status") == "scanning":
                    f["scan"] = {"status": "pending"}
                for t in f.get("tasks", []):
                    if t.get("status") == "rendering":
                        t.update(status="waiting", message="에이전트가 다시 시작돼 처음부터 렌더링해요")
            return q
        def fix_all(q):
            q["log_dir"] = str(self.spool_dir())  # 대기열 창에서 3ds Max 로그를 찾을 수 있게
            return fix(q)
        try:
            self.store.edit(fix_all)
        except Exception:
            log.exception("대기열 복구 실패")

    # ---------------------------------------------------- 공통
    def spool_dir(self):
        d = self.m.spool / "queue"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def launch(self, script, scene, task_file, log_name):
        exe = find_maxbatch(self.m.apps.get("max", {}).get("batch_exe", ""))
        if not exe:
            raise RuntimeError("3dsmaxbatch.exe 를 찾지 못했어요 (3ds Max 2018 이상 필요)")
        self.batch_exe = exe
        logf = self.spool_dir() / log_name
        flags = 0x08000000 if sys.platform == "win32" else 0  # 창 숨김
        cmd = [exe, str(self.res / "max" / script), "-sceneFile", scene, "-mxsString", f"task:{task_file}",
               "-listenerLog", str(logf), "-v", "3"]
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=flags)

    # ---------------------------------------------------- 주기 점검 (Monitor.tick 에서 호출)
    def step(self, now):
        if now - self._last < 2:
            return
        self._last = now
        try:
            self.step_scan(now)
            self.step_render(now)
        except TimeoutError:
            pass
        except Exception:
            log.exception("대기열 처리 오류")
        self.publish()

    def step_scan(self, now):
        if self.scan_proc is not None:
            if self.scan_proc.poll() is None and now - self.scan_cur[2] < 600:
                return
            if self.scan_proc.poll() is None:  # 10분 넘게 걸리면 포기
                self.scan_proc.kill()
            fid, out, _ = self.scan_cur
            self.scan_proc, self.scan_cur = None, None
            self.finish_scan(fid, out)
            return
        if self.proc is not None:
            return  # 렌더링 중에는 점검을 미룬다 (같은 PC 자원 보호)
        q = self.store.load()
        f = next((x for x in sorted(q["files"], key=lambda x: x.get("order", 0))
                  if x["scan"].get("status") == "pending"), None)
        if not f:
            return
        if not os.path.exists(f["path"]):
            self.store.edit(lambda q: self._set_scan(q, f["id"], {"status": "failed", "error": "파일이 없어요"}))
            return
        key = f"scan_{f['id']}"
        out = self.spool_dir() / f"{key}.json"
        out.unlink(missing_ok=True)
        tf = self.spool_dir() / f"{key}.txt"
        tf.write_text(f"out={out}\n", encoding="utf-8")
        try:
            self.scan_proc = self.launch("SID_QueueScan.ms", f["path"], str(tf), f"{key}.log")
        except Exception as e:
            err = str(e)
            self.store.edit(lambda q: self._set_scan(q, f["id"], {"status": "failed", "error": err}))
            self.store.log("error", f"불러오기를 시작하지 못했어요: {err}")
            return
        self.scan_cur = (f["id"], out, now)
        self.store.edit(lambda q: self._set_scan(q, f["id"], {"status": "scanning", "at": now}))
        log.info("대기열 사전 점검 시작: %s", f["path"])
        self.store.log("info", f"불러오기 시작: {Path(f['path']).name}")

    @staticmethod
    def _set_scan(q, fid, scan):
        for f in q["files"]:
            if f["id"] == fid:
                f["scan"] = scan
        return q

    def finish_scan(self, fid, out):
        try:
            res = json.loads(Path(out).read_text(encoding="utf-8-sig"))
        except Exception:
            logf = Path(str(out).replace(".json", ".log"))
            tail = logf.read_text(encoding="utf-8", errors="replace")[-300:] if logf.exists() else ""
            self.store.edit(lambda q: self._set_scan(q, fid, {"status": "failed", "at": time.time(),
                                                               "error": "씬을 열지 못했어요" + (f": {tail}" if tail else "")}))
            self.store.log("error", f"불러오기 실패: 씬을 열지 못했어요\n  3ds Max 로그: {logf}")
            return
        res.update(status="done", at=time.time())
        warns = []
        if not res.get("outputs"):
            warns.append("씬에 출력 저장이 꺼져 있어요 → 대기열이 자동 경로(EXR)로 저장해요")
        res["warnings"] = warns

        def apply(q):
            for f in q["files"]:
                if f["id"] != fid:
                    continue
                f["scan"] = res
                if not f.get("tasks"):  # 처음 점검: 카메라마다 작업 생성 (렌더링 카메라만 체크)
                    cams = res.get("cameras") or [""]
                    main = res.get("render_cam") or cams[0]
                    f["tasks"] = [{"id": new_id("t"), "camera": c, "enabled": c == main, "frames": "",
                                   "output": "", "exists": "", "status": "waiting"} for c in cams]
            return q
        self.store.edit(apply)
        log.info("대기열 사전 점검 완료: %s 카메라 %d개", fid, len(res.get("cameras", [])))
        q = self.store.load()
        name = next((Path(f["path"]).name for f in q["files"] if f["id"] == fid), fid)
        _summary, warns = check_summary(res)
        self.store.log("warn" if warns else "ok", f"로드 완료: {name} · 카메라 {len(res.get('cameras', []))}개"
                       + (" · " + " · ".join(warns) if warns else ""))

    # ---------------------------------------------------- 렌더링
    def step_render(self, now):
        if self.proc is not None:
            if self.proc.poll() is None:
                return
            self.finish_render(now)
            return
        q = self.store.load()
        if not q.get("running") or q.get("paused") or not in_window(q.get("schedule"), now):
            return
        if any(j["app"] == "max" and not j.get("batch") for j in self.m.jobs.values()):
            return  # 직접 하는 렌더링이 있으면 기다린다
        nxt = next(((f, t) for f, t in ordered_tasks(q) if t.get("enabled") and t.get("status") == "waiting"
                    and f["scan"].get("status") == "done"), None)
        if not nxt:
            if not any(t.get("enabled") and t.get("status") == "waiting" for _f, t in ordered_tasks(q)):
                self.finish_queue(q)
            return
        self.start_task(q, *nxt, now)

    def start_task(self, q, f, t, now):
        import monitor_utils as mu
        frames = parse_frames(t.get("frames"), f["scan"])
        scene_outs = f["scan"].get("outputs") or []
        out = t.get("output") or ("" if scene_outs and not (len(f["tasks"]) > 1) else auto_output(f["path"], t.get("camera")))
        outputs = [out] if out else scene_outs
        for o in outputs:  # 저장 폴더가 없으면 새로 만든다
            try:
                Path(o).parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.set_task(t["id"], status="failed", ended=now, message=f"저장 폴더를 만들 수 없어요: {e}")
                return
        policy = t.get("exists") or q["defaults"].get("exists", "backup")
        have = mu.frame_files(outputs, 0, min_age=0)
        if have and policy == "skip":
            frames = [x for x in frames if x not in have]
            if not frames:
                self.set_task(t["id"], status="done", ended=now, message="이미 모든 프레임이 있어요 (건너뜀)")
                return
        elif have and policy == "backup":
            dest = Path(next(iter(have.values()))).parent / ("_이전_" + time.strftime("%Y%m%d_%H%M%S"))
            dest.mkdir(exist_ok=True)
            for p in have.values():
                try:
                    os.replace(p, dest / Path(p).name)
                except OSError:
                    pass
        job = "q_" + t["id"] + "_" + time.strftime("%H%M%S")
        key = f"render_{t['id']}"
        tf = self.spool_dir() / f"{key}.txt"
        tf.write_text(f"job={job}\ncamera={t.get('camera', '')}\nframes={','.join(map(str, frames))}\nout={out}\n"
                      f"spool={self.m.spool}{os.sep}\n", encoding="utf-8")
        try:
            self.proc = self.launch("SID_QueueRender.ms", f["path"], str(tf), f"{key}.log")
        except Exception as e:
            self.set_task(t["id"], status="failed", message=str(e), ended=now)
            self.store.edit(lambda q: q.update(paused=True) or q)
            self.store.log("error", f"렌더링을 시작하지 못했어요: {e}")
            return
        self.cur = (f["id"], t["id"], job, now)
        self.m.on_start({"job": job, "app": "max", "scene": f["path"], "outputs": outputs, "timetype": 4,
                         "pickup": ",".join(map(str, frames)), "expected": len(frames),
                         "renderer": f["scan"].get("renderer", ""), "batch": True, "task": t["id"],
                         "camera": t.get("camera", "")})
        self.set_task(t["id"], status="rendering", job=job, started=now, message="")
        log.info("대기열 렌더링 시작: %s [%s] %d프레임", Path(f["path"]).name, t.get("camera"), len(frames))
        self.store.log("info", f"렌더링 시작: {Path(f['path']).name} · {t.get('camera') or '현재 뷰'} · {len(frames)}프레임"
                               f" → {outputs[0] if outputs else '(씬 설정)'}")

    def finish_render(self, now):
        fid, tid, job, started = self.cur
        rc = self.proc.returncode
        self.proc, self.cur = None, None
        mjob = self.m.jobs.get(job)
        silent = mjob is not None  # 종료 이벤트 없이 끝남 → 비정상 종료 (알림은 아래 대기열 메시지 하나로)
        if mjob is not None:
            self.m.finish(mjob, "crash" if not mjob.get("stop_requested") else "stopped", now, notify=False)
        hist = next((h for h in reversed(self.m.history) if h["id"] == job), None)
        result = hist.get("result") if hist else None
        q = self.store.load()
        _f, t = find_task(q, tid)
        if t is None:
            return
        label = f"{Path(_f['path']).name} · {t.get('camera') or '현재 뷰'}"
        if result == "ok":
            self.set_task(tid, status="done", ended=now, message="")
            self.store.log("ok", f"렌더링 완료: {label} ({fmt_dur(now - started)})")
            return
        if result == "stopped":
            self.set_task(tid, status="stopped", ended=now, message="원격으로 중지됨")
            self.store.log("warn", f"렌더링 중지: {label} · 대기열 일시정지")
            self.store.edit(lambda q: q.update(paused=True) or q)  # 중지하면 대기열도 멈춤
            return
        why = (hist or {}).get("error") or ("3ds Max 백그라운드 렌더링이 비정상 종료됐어요" if result in (None, "crash")
                                           else "프레임이 다 렌더링되지 않았어요")
        if rc not in (0, None) and not hist:
            why = f"렌더링을 시작하지 못했어요 (종료 코드 {rc}). 로그: {self.spool_dir() / ('render_' + tid + '.log')}"
        if hist and hist.get("expected"):
            why += f" ({hist.get('done', 0)}/{hist['expected']} 프레임까지 진행)"
        pol = q["defaults"].get("on_fail", "skip")
        self.store.log("error", f"렌더링 문제: {label} · {why}\n  3ds Max 로그: {self.spool_dir() / ('render_' + tid + '.log')}")
        if pol == "retry" and not t.get("retried"):
            self.set_task(tid, status="waiting", retried=True, message=f"다시 시도: {why}")
            return
        if pol == "stop":
            self.set_task(tid, status="failed", ended=now, message=why)
            self.store.edit(lambda q: q.update(paused=True) or q)
        else:
            self.set_task(tid, status="skipped", ended=now, message=why)
        if not silent and pol != "stop":
            return  # 렌더링 오류 알림은 이미 보냄
        self.m.send(f"⏭️ 대기열 항목 건너뜀 · {self.m.pc}\n{Path(_f['path']).name} [{t.get('camera')}]\n{why}"
                    if pol != "stop" else f"⏸️ 대기열 멈춤 · {self.m.pc}\n{why}", level="warn", kind="queue")

    def finish_queue(self, q):
        if not q.get("running"):
            return
        tasks = [t for _f, t in ordered_tasks(q) if t.get("enabled")]
        done = sum(t.get("status") == "done" for t in tasks)
        bad = [t for t in tasks if t.get("status") in ("failed", "skipped")]
        self.store.edit(lambda q: q.update(running=False) or q)
        self.store.log("ok" if not bad else "warn", f"대기열 끝: {len(tasks)}건 중 {done}건 완료"
                       + (f", {len(bad)}건 건너뜀" if bad else ""))
        if tasks:
            self.m.send(f"🏁 렌더링 대기열 완료 · {self.m.pc}\n{len(tasks)}건 중 {done}건 완료"
                        + (f", {len(bad)}건 건너뜀" if bad else ""), level="ok" if not bad else "warn", kind="queue")

    def set_task(self, tid, **kw):
        def apply(q):
            _f, t = find_task(q, tid)
            if t is not None:
                t.update(kw)
            return q
        self.store.edit(apply)

    # ---------------------------------------------------- 원격 명령
    def command(self, action, args):
        if action == "queue_pause":
            self.store.edit(lambda q: q.update(paused=True) or q)
            return True, "대기열을 일시정지했어요 (지금 렌더링 중인 항목은 끝까지 진행)"
        if action == "queue_resume":
            self.store.edit(lambda q: q.update(paused=False, running=True) or q)
            return True, "대기열을 다시 시작했어요"
        if action == "queue_move":
            fid, d = args.get("file"), int(args.get("dir", 0))
            self.store.edit(lambda q: move_file(q, fid, d) or q)
            return True, "순서를 바꿨어요"
        return False, "알 수 없는 대기열 명령"

    def kill_current(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                import psutil
                p = psutil.Process(self.proc.pid)
                for c in p.children(recursive=True) + [p]:
                    c.kill()
            except Exception:
                self.proc.kill()
            return True
        return False

    def pids(self):
        if self.proc is None:
            return []
        try:
            import psutil
            p = psutil.Process(self.proc.pid)
            return [p.pid] + [c.pid for c in p.children(recursive=True)]
        except Exception:
            return [self.proc.pid]

    # ---------------------------------------------------- 웹으로 보낼 요약
    def snapshot(self):
        q = self.store.load()
        hist_avg = {}
        for h in self.m.history:
            if h.get("frame_secs"):
                hist_avg[os.path.normcase(h.get("scene", ""))] = sum(h["frame_secs"]) / len(h["frame_secs"])
        files = []
        for f in sorted(q["files"], key=lambda x: x.get("order", 0)):
            summary, warns = check_summary(f.get("scan"))
            avg = hist_avg.get(os.path.normcase(f["path"]))
            tasks = []
            for t in f.get("tasks", []):
                n = len(parse_frames(t.get("frames"), f.get("scan")))
                tasks.append({"id": t["id"], "camera": t.get("camera"), "enabled": t.get("enabled"),
                              "status": t.get("status"), "frames": frames_label(t.get("frames"), f.get("scan")),
                              "message": t.get("message", ""), "job": t.get("job"),
                              "eta": round(avg * n) if avg and t.get("status") == "waiting" else None})
            files.append({"id": f["id"], "name": Path(f["path"]).name, "path": f["path"], "check": summary,
                          "warnings": warns, "scan": f["scan"].get("status"), "tasks": tasks})
        return {"running": q.get("running"), "paused": q.get("paused"), "schedule": q.get("schedule"),
                "in_window": in_window(q.get("schedule")), "files": files}

    def publish(self):
        if not self.m.cloud.enabled:
            return
        snap = self.snapshot()
        sig = json.dumps(snap, sort_keys=True)
        if sig != self._sig:
            self._sig = sig
            self.m.cloud.queue(snap)
