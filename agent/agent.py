# -*- coding: utf-8 -*-
"""SID Render Monitor - 렌더링 상태 감시 + 알림 에이전트

3ds Max / After Effects 스크립트가 events 폴더에 남기는 이벤트를 읽고,
렌더링 시작·완료·중단·크래시·멈춤·디스크 부족을 메신저로 알린다.

사용법
  python agent.py                 에이전트 실행
  python agent.py --test          알림 테스트 메시지 보내기
  python agent.py --find-chat     텔레그램 chat_id 찾기
  python agent.py --setup-kakao   카카오톡 '나에게 보내기' 연결
"""
import argparse
import json
import logging
import os
import re
import socket
import statistics
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 이상이 필요합니다.")
import tomllib  # noqa: E402

BASE = Path(__file__).resolve().parent          # 코드·리소스 위치
if getattr(sys, "frozen", False):               # 설치형 윈도우 앱(PyInstaller)으로 실행 중
    BASE = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "SID Render Monitor"
else:
    APP_DIR = Path(os.environ.get("SIDRM_HOME", str(BASE)))
DATA = APP_DIR / "data"
SETTINGS_FILE = APP_DIR / "settings.json"       # 설정 창에서 저장하는 값 (config.toml 보다 우선)
sys.path.insert(0, str(BASE))

import monitor_utils as mu  # noqa: E402
from notifiers import Outbox, build_notifiers  # noqa: E402
from cloud import Cloud  # noqa: E402
from queue_core import QueueRunner  # noqa: E402
from scripts_installer import resource_dir  # noqa: E402

log = logging.getLogger("sidrm")

APP_LABEL = {"max": "3ds Max", "ae": "After Effects"}
# 알림 종류(kind) → 웹 설정 > 알림 의 항목
KIND_CAT = {"start": "start", "progress": "progress", "ok": "done", "error": "problem", "crash": "problem",
            "partial": "problem", "unknown": "problem", "ae_fail": "problem", "stopped": "user_stop",
            "stall": "stall", "idle": "stall", "resume": "stall", "disk": "disk", "queue": "queue",
            "update": "update", "command": "command"}
DEFAULT_KIND_ON = {"command": False}

DEFAULT_ALERTS = {
    "start_notify_after_seconds": 60,
    "min_render_minutes": 2,
    "progress_every_percent": 0,
    "stall_minutes_min": 20,
    "stall_factor": 3.0,
    "disk_warn_gb": 20,
    "stall_first_minutes": 30,
}
AE_FRAME = re.compile(r"PROGRESS:\s+\S+\s+\((\d+)\):")
AE_ERROR = re.compile(r"(aerender ERROR|After Effects error|ERROR:)")
DEFAULT_APPS = {
    "max": {"process_names": ["3dsmax.exe"], "cpu_idle_check": True, "cpu_idle_percent": 5, "cpu_idle_minutes": 10},
    "ae": {"process_names": ["AfterFX.exe", "aerender.exe"], "cpu_idle_check": True,
           "cpu_idle_percent": 3, "cpu_idle_minutes": 15},
}
HELP = ("🤖 SID 렌더링봇 명령어\n"
        "/status - 지금 렌더링 상황 (진행률, 남은 시간, 최신 프레임)\n"
        "/help - 이 도움말")


def setup_logging():
    DATA.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    root = logging.getLogger("sidrm")
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(DATA / "agent.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stdout:  # pythonw 로 실행하면 콘솔이 없다
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)


def read_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_settings(values):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


def apply_settings(cfg, st):
    """설정 창 값(settings.json)을 config 위에 덮어쓴다."""
    g = cfg.setdefault("general", {})
    if st.get("pc_name"):
        g["pc_name"] = st["pc_name"]
    c = cfg.setdefault("cloud", {})
    if st.get("cloud_url"):
        c["url"] = st["cloud_url"]
    if st.get("render_shot_seconds") is not None:
        c["render_window_seconds"] = st["render_shot_seconds"]
    n = cfg.setdefault("notify", {})
    enabled = list(n.get("enabled", []))
    if st.get("telegram_token"):
        n["telegram"] = {**n.get("telegram", {}), "bot_token": st["telegram_token"],
                         "chat_id": st.get("telegram_chat", "")}
        if "telegram" not in enabled:
            enabled.append("telegram")
    wn = st.get("web_notify")  # 웹 대시보드 설정 > 알림 (있으면 이쪽이 우선)
    if wn:
        tgc = wn.get("telegram") or {}
        if tgc.get("token") and tgc.get("chat_id"):
            n["telegram"] = {**n.get("telegram", {}), "bot_token": tgc["token"], "chat_id": str(tgc["chat_id"])}
            if "telegram" not in enabled:
                enabled.append("telegram")
        elif "telegram" in enabled:
            enabled.remove("telegram")  # 웹에서 연동을 해제함
        cfg.setdefault("alerts", {})["kinds"] = wn.get("kinds") or {}
        if wn.get("progress_step") is not None:
            cfg["alerts"]["progress_every_percent"] = int(wn["progress_step"])
        cfg["web_notify_v"] = wn.get("v")
    n["enabled"] = enabled
    if st.get("gpu_render") is not None:
        cfg.setdefault("apps", {}).setdefault("max", {})["cpu_idle_check"] = not st["gpu_render"]
    return cfg


def load_config(path):
    cfg = {}
    if path and Path(path).exists():
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
    apply_settings(cfg, read_settings())
    cfg["alerts"] = {**DEFAULT_ALERTS, **cfg.get("alerts", {})}
    apps = {k: dict(v) for k, v in DEFAULT_APPS.items()}
    for k, v in cfg.get("apps", {}).items():
        apps.setdefault(k, {}).update(v)
    cfg["apps"] = apps
    return cfg


class Monitor:
    def __init__(self, cfg):
        self.cfg = cfg
        g = cfg.get("general", {})
        self.pc = g.get("pc_name") or socket.gethostname()
        self.spool = Path(g.get("spool_dir", "C:/SIDRenderMonitor/events"))
        self.spool.mkdir(parents=True, exist_ok=True)
        for old in (self.spool / "cmd").glob("cmd_*.txt"):  # 이전 실행에서 남은 원격 명령은 버림
            old.unlink(missing_ok=True)
        self.poll = float(g.get("poll_seconds", 2))
        self.alerts = cfg["alerts"]
        self.apps = cfg["apps"]
        self.outbox = Outbox(build_notifiers(cfg, DATA))
        self.procs = {app: mu.ProcWatch(c.get("process_names", [])) for app, c in self.apps.items()}
        self.jobs, self.history = {}, []
        self.proc_missing, self.disk_alerted, self.children = {}, {}, {}
        self._last_proc = self._last_disk = self._last_clean = self._last_stage = 0.0
        self.cloud = Cloud(cfg, DATA)
        self.cloud.on_notify = self.apply_web_notify
        self.pending_cmds = {}  # 3ds Max 스크립트 응답을 기다리는 명령 {id: 마감 시각}
        self._force_shot = False
        self.vray_log = os.path.expandvars(self.apps.get("max", {}).get("vray_log", "%TEMP%\\vraylog.txt"))
        self.dirty = False
        self.load_state()
        self.queue = QueueRunner(self, APP_DIR, resource_dir())

    # ------------------------------------------------------------ 상태 저장
    def load_state(self):
        p = DATA / "state.json"
        if not p.exists():
            return
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
            self.jobs, self.history = s.get("jobs", {}), s.get("history", [])
            now = time.time()
            for jid in [k for k, j in self.jobs.items() if j.get("batch")]:  # 대기열 렌더링은 대기열이 다시 실행
                self.history = (self.history + [dict(self.jobs.pop(jid), status="finished", result="unknown",
                                                     ended=now)])[-20:]
            for j in self.jobs.values():  # 에이전트가 꺼져 있던 시간은 멈춤으로 보지 않음
                j["last_progress"] = j["last_busy"] = now
            if self.jobs:
                log.info("진행 중이던 렌더링 %d건을 이어서 감시합니다", len(self.jobs))
        except Exception as e:
            log.warning("state.json 읽기 실패: %s", e)

    def save_state(self):
        if not self.dirty:
            return
        tmp = DATA / "state.json.tmp"
        tmp.write_text(json.dumps({"jobs": self.jobs, "history": self.history}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, DATA / "state.json")
        self.dirty = False

    # ------------------------------------------------------------ 메인 루프
    def run(self):
        log.info("SID Render Monitor 시작 (PC: %s, 이벤트 폴더: %s)", self.pc, self.spool)
        if not self.outbox.notifiers:
            log.warning("활성화된 알림 채널이 없습니다. config.toml 의 [notify] 를 확인하세요.")
        self.stopped = False
        while not self.stopped:
            try:
                self.step()
            except KeyboardInterrupt:
                raise
            except Exception:
                log.exception("처리 중 오류")
            time.sleep(self.poll)

    def stop(self):
        self.stopped = True
        self.cloud.stopped = True

    def step(self):
        self.handle_remote()
        self.process_spool()
        self.tick()
        self.handle_commands()
        self.outbox.flush()
        mu.prevent_sleep(bool(self.jobs))
        self.save_state()
        self.cleanup()

    def apply_web_notify(self, wn):
        """웹 설정 > 알림 을 받아 저장하고 바로 적용 (텔레그램 연동·알림 종류·진행률 간격)."""
        st = read_settings()
        st["web_notify"] = wn
        write_settings(st)
        cfg = apply_settings({"notify": {"enabled": [x for x in self.cfg.get("notify", {}).get("enabled", []) if x != "telegram"]}}, st)
        self.outbox = Outbox(build_notifiers({**self.cfg, "notify": cfg["notify"]}, DATA))
        self.alerts.update(kinds=cfg["alerts"].get("kinds", {}),
                           progress_every_percent=cfg["alerts"].get("progress_every_percent", self.alerts["progress_every_percent"]))
        self.cloud.refresh_info()  # 웹에 '적용됨'이 바로 보이게
        log.info("웹에서 바꾼 알림 설정 적용 (텔레그램 %s)", "켜짐" if any(type(x).__name__ == "TelegramNotifier" for x in self.outbox.notifiers) else "꺼짐")

    def send(self, text, image=None, level="info", job=None, kind=None, mirror=True):
        log.info("알림: %s", text.splitlines()[0])
        if mirror and self.cloud.enabled:
            self.cloud.event(job["id"] if job else None, level, kind, text)
            if level in ("warn", "error"):
                self._force_shot = True
        cat = KIND_CAT.get(kind)
        if cat and self.alerts.get("kinds", {}).get(cat, DEFAULT_KIND_ON.get(cat, True)) is False:
            log.info("알림 끔(%s): 메신저로는 보내지 않음", cat)
            return
        if job and self.cloud.enabled:
            text += f"\n🔗 {self.cloud.job_url(job['id'])}"
        self.outbox.send(text, image)

    # ------------------------------------------------------------ 웹 대시보드용 스냅샷
    def frame_num(self, job, idx):
        spec = job.get("frames_spec")
        if isinstance(spec, list):
            return spec[idx] if idx < len(spec) else idx
        if isinstance(spec, dict):
            return spec["start"] + idx * spec.get("nth", 1)
        return idx

    def push(self, job):
        self.dirty = True  # 경고 상태 등도 state.json 에 저장 (재시작 후 중복 알림 방지)
        if not self.cloud.enabled:
            return
        exp, done = job["expected"], job["done"]
        n = exp or done
        states = "D" * min(done, n or 0)
        if n and len(states) < n:
            rest = n - len(states)
            states += ("R" + "Q" * (rest - 1)) if job["status"] == "active" else "Q" * rest
        avg = self.avg_frame(job)
        self.cloud.job({
            "id": job["id"], "app": job["app"], "scene": job["scene"], "renderer": job.get("renderer"),
            "status": job["status"], "result": job.get("result"), "expected": exp, "done": done,
            "frames": job.get("frames_spec"), "states": states,
            "frame_secs": [round(x, 1) for x in job.get("secs_all", [])][:20000],
            "outputs": job["outputs"], "items": job.get("items"), "started": job["started"],
            "ended": job.get("ended"), "warned": job["warned"], "avg": round(avg, 1) if avg else None,
            "eta": self.eta(job), "stage": job.get("stage"), "paused": bool(job.get("paused")),
            "batch": bool(job.get("batch")), "camera": job.get("camera"), "disk": job.get("disk"),
        })

    def latest_output(self, job):
        """이번 렌더링에서 저장된 가장 최근 프레임의 본 이미지 파일."""
        files = mu.frame_files(job["outputs"], job["started"] - 5, min_age=0)
        if files:
            return files[max(files, key=lambda k: -1 if k is None else k)]
        return mu.newest_image(job["outputs"], job["started"] - 5)

    def scan_thumbs(self, job, final=False):
        """출력 폴더의 실제 렌더링 파일로 프레임 썸네일을 만든다 (파일 이름의 프레임 번호 기준).

        렌더링이 끝난 프레임만 처리하고, 한 번에 최대 6장씩 (PC 부담을 줄이려고) 처리한다.
        """
        if not self.cloud.enabled:
            return
        files = mu.frame_files(job["outputs"], job["started"] - 5, min_age=0 if final else 2)
        if not files:
            return
        sizes = []  # 프레임 파일 평균 크기 → 남은 프레임에 필요한 용량 예측 (디스크 경고)
        for path in list(files.values())[-20:]:
            try:
                sizes.append(os.path.getsize(path))
            except OSError:
                pass
        if sizes:
            job["frame_mb"] = round(sum(sizes) / len(sizes) / 1024 ** 2, 2)
        have = set(job.get("thumbed", []))
        done = None if final or job["expected"] == 1 else {self.frame_num(job, i) for i in range(job["done"])}
        num = {fr: (self.frame_num(job, 0) if fr is None else fr) for fr in files}
        todo = [fr for fr in files if num[fr] not in have and (done is None or num[fr] in done)]
        if not todo:
            return
        todo.sort(key=lambda fr: num[fr], reverse=True)
        newest = todo[0]
        for fr in todo[:6]:
            src = files[fr]
            if fr is newest or fr == newest:  # 가장 최근 프레임은 큰 이미지도 (최근 완료 프레임 패널)
                big = mu.make_thumbnail(src, DATA / "thumbs", max_side=1280)
                if not big:
                    continue
                self.cloud.image(f"last:{job['id']}", big)
                small = mu.make_thumbnail(big, DATA / "thumbs", max_side=480, fmt="webp", target_kb=10)
            else:
                small = mu.make_thumbnail(src, DATA / "thumbs", max_side=480, fmt="webp", target_kb=10)
            if small:
                self.cloud.image(f"thumb:{job['id']}:{num[fr]}", small, delete=True)
                have.add(num[fr])
        job["thumbed"] = sorted(have)[-20000:]
        self.dirty = True

    # ------------------------------------------------------------ 이벤트
    # ------------------------------------------------------------ 원격 명령 (웹 버튼)
    def handle_remote(self):
        for c in self.cloud.take_commands():
            cid, action = c.get("id"), c.get("action")
            try:
                res = self.run_command(c)
            except Exception as e:
                log.exception("원격 명령 오류")
                res = (False, f"오류: {e}")
            if res is not None:  # None: 3ds Max 스크립트 응답을 기다리는 중
                ok, msg = res
                log.info("원격 명령 %s → %s %s", action, "성공" if ok else "실패", msg)
                self.cloud.cmd_result(cid, ok, msg)

    def max_pids(self):
        pw = self.procs.get("max")
        return list(pw.procs) if pw else []

    def target_job(self, c, active=True):
        jid = c.get("job")
        if active:
            job = self.jobs.get(jid) if jid else None
            return job or (next(iter(self.jobs.values())) if not jid and self.jobs else None)
        return next((h for h in reversed(self.history) if h["id"] == jid), None)

    def run_command(self, c):
        action = c.get("action")
        if action.startswith("queue_"):
            return self.queue.command(action, c.get("args") or {})
        if action == "sysinfo":  # 웹에서 시스템 리소스 새로고침
            self.cloud.refresh_info()
            return True, "시스템 정보를 새로 보냈어요"
        if action in ("stop", "pause", "resume"):
            job = self.target_job(c)
            if not job:
                return False, "진행 중인 렌더링이 없어요"
            return getattr(self, f"cmd_{action}")(job)
        if action == "start":
            pol = (c.get("args") or {}).get("exists", "")
            return self.cmd_max_render(c, "render", exists=pol if pol in ("backup", "skip", "overwrite") else "")
        if action == "continue":
            job = self.target_job(c, active=False)
            if not job:
                return False, "이어서 렌더링할 기록을 찾지 못했어요"
            if job["app"] != "max":
                return False, "이어서 렌더링은 3ds Max 렌더링만 가능해요 (AE는 '다시 렌더링')"
            return self.cmd_max_render(c, "continue", job["scene"])
        if action == "rerender":
            job = self.target_job(c, active=False)
            if not job or job["app"] != "ae" or not job.get("aerender"):
                return False, "다시 렌더링할 After Effects 기록을 찾지 못했어요"
            if any(j["app"] == "ae" for j in self.jobs.values()):
                return False, "After Effects 렌더링이 이미 진행 중이에요"
            new_id = "ae_" + time.strftime("%Y%m%d%H%M%S")
            self.on_ae_request({"job": new_id, "project": job["scene"], "aerender": job["aerender"],
                                "expected": job["expected"], "outputs": job["outputs"], "items": job.get("items", [])})
            return (True, "백그라운드 렌더링을 다시 시작했어요") if new_id in self.jobs else (False, "시작하지 못했어요")
        return False, f"알 수 없는 명령: {action}"

    def cmd_stop(self, job):
        job["stop_requested"] = True
        if job.get("batch"):
            import winctl
            if job.get("paused"):
                winctl.suspend(self.queue.pids(), False)
            job["paused"] = False
            if self.queue.kill_current():
                return True, "대기열 렌더링을 중지했어요. 대기열은 일시정지돼요 (다시 시작하면 다음 항목부터)"
            return False, "대기열 렌더링 프로세스를 찾지 못했어요"
        if job.get("managed"):
            import winctl
            if job.get("paused"):
                winctl.suspend([job["pid"]], False)
            child = self.children.get(job["id"])
            try:
                import psutil
                p = psutil.Process(job["pid"])
                for q in p.children(recursive=True) + [p]:
                    q.terminate()
            except Exception:
                if child:
                    child.terminate()
            return True, "After Effects 백그라운드 렌더링을 종료했어요"
        import winctl
        pids = self.max_pids()
        if job.get("paused") and job.get("pause_method") == "suspend":
            winctl.suspend(pids, False)
        job["paused"] = False
        ok, msg, seen = winctl.click(pids, "cancel")
        if ok:
            return True, f"렌더링 취소: {msg}"
        if winctl.press_escape(pids):
            return True, "렌더링 창에 ESC(취소)를 보냈어요" + (f" (찾은 버튼: {', '.join(seen)})" if seen else "")
        return False, msg + (f" (찾은 버튼: {', '.join(seen)})" if seen else "")

    def cmd_pause(self, job):
        if job.get("paused"):
            return True, "이미 일시정지 상태예요"
        import winctl
        if job.get("managed") or job.get("batch"):
            if not winctl.suspend(self.queue.pids() if job.get("batch") else [job["pid"]], True):
                return False, "프로세스를 일시정지하지 못했어요"
            job.update(paused=True, pause_method="suspend")
            self.push(job)
            return True, "백그라운드 렌더링을 일시정지했어요 (메모리는 그대로 유지)"
        pids = self.max_pids()
        ok, msg, seen = winctl.click(pids, "pause")
        if ok:  # V-Ray 가 Pause 버튼을 따르는지 10초 뒤 CPU 로 확인
            job.update(paused=True, pause_method="button", _pause_check=time.time() + 10)
            self.push(job)
            return True, f"{msg} (10초 뒤 실제로 멈췄는지 확인해요)"
        if winctl.suspend(pids, True):
            job.update(paused=True, pause_method="suspend")
            self.push(job)
            return True, "3ds Max를 일시정지했어요. 재개할 때까지 Max 화면도 멈춰 있어요"
        return False, msg

    def verify_pause(self, job):
        job.pop("_pause_check", None)
        pw = self.procs.get("max")
        limit = self.apps.get("max", {}).get("cpu_idle_percent", 5) * 2
        if job.get("pause_method") == "button" and pw and pw.cpu is not None and pw.cpu > limit:
            import winctl
            winctl.click(self.max_pids(), "resume")  # 버튼 상태를 되돌리고 프로세스째 정지
            if winctl.suspend(self.max_pids(), True):
                job["pause_method"] = "suspend"
                self.send(f"⏸️ 일시정지 방식 변경 · {self.pc}\n{self.scene(job)}\nPause 버튼이 V-Ray에 적용되지 않아 "
                          f"3ds Max를 프로세스째 일시정지했어요. 재개할 때까지 Max 화면도 멈춰 있어요.",
                          level="info", job=job, kind="command")

    def detect_local_pause(self, job, now):
        """PC 앞에서 렌더링 진행 창의 Pause 를 눌렀는지 확인 (버튼이 Resume 으로 바뀜)."""
        try:
            import winctl
            state = winctl.dialog_state(self.max_pids())
        except Exception:
            return
        if state == "paused" and not job.get("paused"):
            job.update(paused=True, pause_method=job.get("pause_method") or "local", warned=None)
            self.push(job)
            if job["pause_method"] == "local":
                self.cloud.event(job["id"], "info", "pause", f"⏸️ PC에서 렌더링을 일시정지했어요 · {self.pc}\n{self.scene(job)}\n"
                                                             f"일시정지 중에는 멈춤 경고를 보내지 않아요.")
        elif state == "running" and job.get("paused") and job.get("pause_method") in ("local", "button"):
            was_local = job.get("pause_method") == "local"
            job.update(paused=False, pause_method=None)
            job["last_progress"] = job["last_busy"] = now
            self.push(job)
            if was_local:
                self.cloud.event(job["id"], "ok", "resume", f"▶️ PC에서 렌더링을 재개했어요 · {self.pc}\n{self.scene(job)}")

    def cmd_resume(self, job):
        if not job.get("paused"):
            return True, "일시정지 상태가 아니에요"
        import winctl
        pids = self.queue.pids() if job.get("batch") else [job["pid"]] if job.get("managed") else self.max_pids()
        if job.get("pause_method") == "suspend":
            ok = winctl.suspend(pids, False)
            msg = "렌더링을 재개했어요" if ok else "재개하지 못했어요"
        else:
            ok, msg, _seen = winctl.click(pids, "resume")
            if not ok:
                ok, msg, _seen = winctl.click(pids, "pause")  # 같은 버튼이 토글인 경우
        if ok:
            job["paused"] = False
            job.pop("_pause_check", None)
            job["last_progress"] = job["last_busy"] = time.time()
            self.push(job)
        return ok, msg

    def cmd_max_render(self, c, action, scene="", exists=""):
        """3ds Max 스크립트에 렌더링 시작을 요청 (Max 가 한가할 때 2초 안에 처리)."""
        pw = self.procs.get("max")
        if pw is not None and not pw.alive:
            return False, "3ds Max가 꺼져 있어요"
        if any(j["app"] == "max" and not j.get("batch") for j in self.jobs.values()):
            return False, "3ds Max가 이미 렌더링 중이에요"
        d = self.spool / "cmd"
        d.mkdir(exist_ok=True)
        cid = int(c["id"])
        tmp = d / f"cmd_{cid}.tmp"
        tmp.write_text(f"id={cid}\naction={action}\nscene={scene}\nexists={exists}\n", encoding="utf-8")
        os.replace(tmp, d / f"cmd_{cid}.txt")
        self.pending_cmds[cid] = time.time() + 25
        return None

    def process_spool(self):
        for f in sorted(self.spool.glob("evt_*.json")):
            try:
                e = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception as ex:
                if time.time() - f.stat().st_mtime > 30:
                    bad = self.spool / "bad"
                    bad.mkdir(exist_ok=True)
                    os.replace(f, bad / f.name)
                    log.warning("읽을 수 없는 이벤트 파일을 bad 폴더로 옮김: %s (%s)", f.name, ex)
                continue
            try:
                self.handle_event(e)
            finally:
                f.unlink(missing_ok=True)

    def handle_event(self, e):
        t = e.get("type")
        if t == "start":
            self.on_start(e)
        elif t == "frame":
            job = self.jobs.get(e.get("job"))
            if job:
                self.progress(job, int(e.get("n", 0)), time.time())
                job["_thumb_scan"] = 0  # 다음 점검 때 바로 썸네일 확인
        elif t == "end":
            self.on_end(e)
        elif t == "ae_request":
            self.on_ae_request(e)
        elif t == "cmd_result":  # 3ds Max 스크립트가 원격 명령을 처리한 결과
            cid = int(e.get("id", 0))
            if self.pending_cmds.pop(cid, None) is not None:
                self.cloud.cmd_result(cid, e.get("ok"), e.get("message", ""))
        else:
            log.warning("알 수 없는 이벤트: %s", e)

    def on_start(self, e):
        app, now = e.get("app", "max"), time.time()
        batch = bool(e.get("batch"))
        for j in list(self.jobs.values()):
            if j["app"] == app and bool(j.get("batch")) == batch:  # 종료 이벤트를 못 받은 이전 작업 정리
                self.finish(j, "unknown", now, notify=False)
        tt = e.get("timetype")
        frames_desc = (f"{e.get('astart')}~{e.get('aend')}" if tt == 2
                       else f"{e.get('rstart')}~{e.get('rend')}" if tt == 3
                       else (e.get("pickup") or "") if tt == 4 else "")
        outputs = [o for o in e.get("outputs", []) if o]
        job = {
            "id": e["job"], "app": app, "scene": e.get("scene", ""), "outputs": outputs,
            "expected": mu.expected_frames(e), "frames_desc": frames_desc, "items": e.get("items", []),
            "renderer": e.get("renderer", ""), "done": 0, "started": now, "last_progress": now,
            "last_busy": now, "frame_secs": [], "first_frame_sec": None, "status": "active",
            "start_notified": False, "warned": None, "pct_sent": 0,
            "seq_tracked": app == "ae" and any("[#" in mu.basename(o) for o in outputs),
        }
        nth = max(1, int(e.get("nth", 1) or 1))
        if app == "ae":
            job["frames_spec"] = {"start": 1, "end": job["expected"], "nth": 1} if job["expected"] else None
        elif tt == 2:
            job["frames_spec"] = {"start": int(e.get("astart", 0)), "end": int(e.get("aend", 0)), "nth": nth}
        elif tt == 3:
            job["frames_spec"] = {"start": int(e.get("rstart", 0)), "end": int(e.get("rend", 0)), "nth": nth}
        elif tt == 4:
            job["frames_spec"] = mu.pickup_list(e.get("pickup", ""))
        else:
            job["frames_spec"] = None
        job["secs_all"] = []
        if batch:  # 렌더링 대기열(3dsmaxbatch): 창이 없고 프로세스는 대기열 엔진이 직접 관리
            job.update(batch=True, queue_task=e.get("task"), camera=e.get("camera", ""), start_notified=True)
        self.jobs[job["id"]] = job
        self.dirty = True
        self.push(job)
        log.info("렌더링 시작 감지: %s (%s, %s프레임)", self.scene(job), job["id"], job["expected"])

    # ------------------------------------------------------------ After Effects (aerender 백그라운드 렌더링)
    def on_ae_request(self, e):
        exe, proj = e.get("aerender", ""), e.get("project", "")
        if not os.path.exists(exe) or not os.path.exists(proj):
            self.send(f"❌ AE 렌더링을 시작하지 못했어요 · {self.pc}\n프로젝트: {mu.basename(proj)}\n"
                      f"aerender.exe 또는 프로젝트 파일을 찾을 수 없어요.", level="error", kind="ae_fail")
            return
        self.on_start(dict(e, type="start", app="ae", scene=proj))
        job = self.jobs[e["job"]]
        logdir = DATA / "ae_logs"
        logdir.mkdir(exist_ok=True)
        log_path = logdir / f"{job['id']}.log"
        flags = 0x08000000 if sys.platform == "win32" else 0  # 콘솔 창 숨김
        with open(log_path, "wb") as lf:
            p = subprocess.Popen([exe, "-project", proj], stdout=lf, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
        self.children[job["id"]] = p
        job.update(managed=True, pid=p.pid, log=str(log_path), log_pos=0, comps_done=0, errors=[], aerender=exe,
                   seq_tracked=False, start_notified=True)
        self.push(job)
        self.send(self.msg_start(job), level="info", job=job, kind="start")

    def poll_ae(self, job, now):
        child = self.children.get(job["id"])
        if child is not None:
            rc = child.poll()
            alive = rc is None
        else:  # 에이전트가 재시작된 경우
            rc, alive = None, mu.pid_alive(job.get("pid"))
        try:
            with open(job["log"], "rb") as f:
                f.seek(job["log_pos"])
                data = f.read()
        except OSError:
            data = b""
        if alive:
            data = data[: data.rfind(b"\n") + 1]  # 완성된 줄만 읽기
        job["log_pos"] += len(data)
        done = job["done"]
        for ln in mu.decode_console(data).splitlines():
            if AE_FRAME.search(ln):
                done += 1
            elif "Finished composition" in ln:
                job["comps_done"] += 1
            elif AE_ERROR.search(ln):
                job["errors"] = (job["errors"] + [ln.strip()])[-5:]
        if done > job["done"]:
            self.progress(job, done, now)
        if alive:
            return
        self.children.pop(job["id"], None)
        exp, n_items = job["expected"], len(job.get("items", [])) or 1
        finished = job["comps_done"] >= n_items or (exp and job["done"] >= exp)
        if job.get("stop_requested") and not finished:
            result = "stopped"
        elif rc not in (None, 0) or (job["errors"] and not finished):
            result = "error"
        elif finished:
            result = "ok"
            if exp:
                job["done"] = exp
        else:
            result = "crash"
        job["error"] = "\n".join(job["errors"][-3:]) or (f"aerender 종료 코드 {rc}" if rc not in (None, 0) else "")
        self.finish(job, result, now)

    def progress(self, job, n, now):
        if n <= job["done"]:
            return
        delta, dt = n - job["done"], now - job["last_progress"]
        if job["done"] == 0:
            job["first_frame_sec"] = dt / delta  # 첫 프레임은 사전 계산이 포함돼 평균에서 뺌
            if delta > 1:
                job["frame_secs"] += [dt / delta] * min(delta - 1, 50)
        else:
            job["frame_secs"] = (job["frame_secs"] + [dt / delta] * min(delta, 50))[-50:]
        job["secs_all"] = (job.get("secs_all", []) + [dt / delta] * delta)[:20000]
        job["done"], job["last_progress"], job["last_busy"] = n, now, now
        self.dirty = True
        self.push(job)
        if job["warned"]:
            job["warned"] = None
            self.send(f"▶️ 렌더링 다시 진행 중 · {self.pc}\n{self.scene(job)}\n{self.frames_str(job)}",
                      level="ok", job=job, kind="resume")
        self.maybe_progress_msg(job)

    def on_end(self, e):
        job = self.jobs.get(e.get("job"))
        if not job:
            log.warning("시작 기록이 없는 종료 이벤트: %s", e.get("job"))
            return
        now = time.time()
        if job["app"] == "max":
            n = int(e.get("frames", 0) or 0)
            if n > job["done"]:
                job["warned"] = None
                self.progress(job, n, now)
            exp = job["expected"]
            # 프레임 이벤트가 하나도 없으면(단일 이미지 등) 개수로 판단할 수 없어 완료로 본다
            result = "ok" if (exp is None or job["done"] == 0 or job["done"] >= exp) else "partial"
            if e.get("error"):  # 대기열(백그라운드) 렌더링 스크립트가 보낸 오류
                job["error"] = str(e["error"])[:300]
                if result != "ok":
                    result = "stopped" if job.get("stop_requested") else "error"
            if result == "partial":
                result = self.classify_early_end(job)
        else:
            results = e.get("results", [])
            job["results"], job["error"] = results, e.get("error", "")
            st = [r.get("status") for r in results]
            if job["error"] or "ERR_STOPPED" in st:
                result = "error"
            elif "USER_STOPPED" in st:
                result = "stopped"
            elif st and all(s == "DONE" for s in st):
                result = "ok"
                if job["expected"]:
                    job["done"] = job["expected"]
            else:
                result = "partial"
        self.finish(job, result, now, thumb=e.get("thumb"))

    def classify_early_end(self, job):
        """프레임이 덜 끝났을 때: 사용자가 멈춘 건지(오류 아님), 오류인지 구분."""
        if job.get("stop_requested"):
            job["stop_by"] = "web"
            return "stopped"
        reason, line = mu.vray_end_reason(self.vray_log, job["started"])
        if reason == "error":
            job["error"] = line[:300]
            return "error"
        try:
            import winctl
            age = winctl.user_input_age()
        except Exception:
            age = None
        if job.get("batch"):
            age = None  # 백그라운드 렌더링은 PC 앞의 키보드·마우스와 상관없음
        if reason == "user" or (age is not None and age <= 20):
            job["stop_by"] = "pc"  # PC 앞에서 Cancel·ESC 를 누른 것으로 판단
            return "stopped"
        return "partial"

    def finish(self, job, result, now, thumb=None, notify=True):
        job.update(status="finished", result=result, ended=now)
        self.jobs.pop(job["id"], None)
        self.proc_missing.pop(job["id"], None)
        self.history = (self.history + [job])[-20:]
        self.dirty = True
        try:
            self.scan_thumbs(job, final=True)
        except Exception:
            log.exception("썸네일 처리 오류")
        self.push(job)
        dur = now - job["started"]
        log.info("렌더링 종료: %s → %s (%s)", self.scene(job), result, mu.fmt_dur(dur))
        if not notify:
            return
        if result == "ok" and dur < self.alerts["min_render_minutes"] * 60 and not job["start_notified"]:
            return  # 짧은 테스트 렌더링은 조용히 넘어감
        image = None
        src = self.latest_output(job)  # 실제 저장된 마지막 프레임 (Max 프레임 버퍼 캡처는 V-Ray 사용 시 틀릴 수 있음)
        if not src and thumb and os.path.exists(thumb):
            src = thumb
        if src:
            image = mu.make_thumbnail(src, DATA / "thumbs")
        level = {"ok": "ok", "partial": "warn", "stopped": "info"}.get(result, "error")  # 사용자가 멈춘 건 문제 아님
        self.send(self.msg_end(job, result, dur), image, level=level, job=job, kind=result)

    # ------------------------------------------------------------ 주기 점검
    def tick(self):
        now = time.time()
        a = self.alerts
        sampled = False
        if now - self._last_proc >= 5:
            for pw in self.procs.values():
                pw.sample()
            self._last_proc, sampled = now, True

        for job in list(self.jobs.values()):
            el = now - job["started"]
            cfg = self.apps.get(job["app"], {})
            managed = job.get("managed", False)
            pw = None if managed or job.get("batch") else self.procs.get(job["app"])

            if managed:
                self.poll_ae(job, now)
                if job["status"] != "active":
                    continue
                if job.get("paused"):
                    job["last_progress"] = job["last_busy"] = now
                if not job["warned"] and job["done"] == 0 and el > a["stall_first_minutes"] * 60:
                    job["warned"] = "stall"
                    self.push(job)
                    self.send(f"⚠️ 렌더링이 멈춘 것 같아요 · {self.pc}\n{self.scene(job)}\n"
                              f"시작 후 {mu.fmt_dur(el)} 동안 완료된 프레임이 없어요.", level="warn", job=job, kind="stall")

            if job.get("paused"):  # 원격 일시정지 중에는 멈춤 경고를 하지 않음
                job["last_progress"] = job["last_busy"] = now
                if job.get("_pause_check") and now >= job["_pause_check"]:
                    self.verify_pause(job)

            if not job["start_notified"] and el >= a["start_notify_after_seconds"]:
                job["start_notified"] = True
                self.dirty = True
                self.send(self.msg_start(job), level="info", job=job, kind="start")

            if job["seq_tracked"] and now - job.get("_scan", 0) >= 10:
                job["_scan"] = now
                n = mu.count_sequence_frames(job["outputs"], job["started"] - 2)
                if n:
                    self.progress(job, n, now)

            if pw and sampled:
                if not pw.alive:  # 렌더링 중 프로그램이 사라짐 → 크래시
                    first = self.proc_missing.setdefault(job["id"], now)
                    if now - first >= 8:
                        self.finish(job, "crash", now)
                    continue
                self.proc_missing.pop(job["id"], None)
                if pw.cpu is not None and pw.cpu >= cfg.get("cpu_idle_percent", 5):
                    job["last_busy"] = now
                    if job["warned"] == "idle":
                        job["warned"] = None
                        self.push(job)
                        self.send(f"▶️ 렌더링 다시 진행 중 · {self.pc}\n{self.scene(job)}\n{self.frames_str(job)}",
                                  level="ok", job=job, kind="resume")

            if (not job["warned"] and job["done"] >= 1 and job["expected"] != 1
                    and (job["app"] == "max" or job["seq_tracked"] or managed)):
                avg = self.avg_frame(job)
                limit = max(a["stall_minutes_min"] * 60, a["stall_factor"] * avg)
                if now - job["last_progress"] > limit:
                    job["warned"] = "stall"
                    self.push(job)
                    nxt = self.frame_num(job, job["done"])
                    self.send(f"⚠️ 렌더링이 멈춘 것 같아요 · {self.pc}\n{self.scene(job)}\n"
                              f"프레임 {nxt}에서 {mu.fmt_dur(now - job['last_progress'])} 동안 진행 없음"
                              f" (평소 프레임당 {mu.fmt_dur(avg)})\n진행: {self.frames_str(job)}"
                              + (f"\nV-Ray: {job['stage']['text']} {job['stage']['pct']:.0f}%" if job.get("stage") else ""),
                              level="warn", job=job, kind="stall")

            idle_min = cfg.get("cpu_idle_minutes", 10)
            if (not job["warned"] and cfg.get("cpu_idle_check", True) and pw and pw.alive
                    and now - job["last_busy"] > idle_min * 60):
                job["warned"] = "idle"
                self.push(job)
                self.send(f"⚠️ 렌더링이 멈춘 것 같아요 · {self.pc}\n{self.scene(job)}\n"
                          f"{APP_LABEL.get(job['app'], job['app'])} CPU 사용률이 {idle_min}분째 "
                          f"{cfg.get('cpu_idle_percent', 5)}% 미만이에요. 오류 창이 떠 있는지 확인해 주세요.\n"
                          f"프레임 {self.frame_num(job, job['done'])} 렌더링 중 · 경과 {mu.fmt_dur(el)}",
                          level="warn", job=job, kind="idle")

        if self.jobs and now - self._last_disk >= 60:
            self._last_disk = now
            self.check_disk(now)

        for job in list(self.jobs.values()):
            if now - job.get("_thumb_scan", 0) >= 5:
                job["_thumb_scan"] = now
                try:
                    self.scan_thumbs(job)
                except Exception:
                    log.exception("썸네일 처리 오류")

        if now - self._last_stage >= 5:
            self._last_stage = now
            for job in self.jobs.values():
                if job["app"] == "max" and job.get("pause_method") != "suspend" and not job.get("batch"):
                    self.detect_local_pause(job, now)
                if job["app"] == "max":
                    st = mu.vray_stage(self.vray_log, job["started"])
                    if st and (st["text"], round(st["pct"])) != (
                            (job.get("stage") or {}).get("text"), round((job.get("stage") or {}).get("pct", -1))):
                        job["stage"] = st
                        self.push(job)
                elif now - job.get("_last_img", 0) >= 60:  # AE: 출력 폴더의 최신 이미지
                    job["_last_img"] = now
                    src = mu.newest_image(job["outputs"], job["started"] - 5)
                    t = mu.make_thumbnail(src, DATA / "thumbs") if src else None
                    if t:
                        self.cloud.image(f"last:{job['id']}", t)

        self.queue.step(now)
        max_rendering = any(j["app"] == "max" and not j.get("batch") for j in self.jobs.values())
        render_pids = list(self.procs["max"].procs) if max_rendering and "max" in self.procs else None
        self.cloud.periodic({app: pw.alive for app, pw in self.procs.items()}, self._force_shot, render_pids)
        for cid, deadline in list(self.pending_cmds.items()):
            if now > deadline:
                self.pending_cmds.pop(cid)
                (self.spool / "cmd" / f"cmd_{cid}.txt").unlink(missing_ok=True)  # 늦게 실행되지 않도록 삭제
                self.cloud.cmd_result(cid, False, "3ds Max가 응답하지 않아요. Max가 켜져 있는지, 다른 작업(대화상자 등) 중인지 "
                                                  "확인하세요. 스크립트를 처음 설치했다면 Max를 다시 시작해야 해요.")
        self._force_shot = False

    def check_disk(self, now):
        limit = self.alerts["disk_warn_gb"]
        drives = {}
        for job in self.jobs.values():
            for o in job["outputs"]:
                drives.setdefault(mu.drive_root(o), job)
        for root, job in drives.items():
            free = mu.disk_free_gb(root)
            if free is None:
                continue
            need = None
            if job.get("frame_mb") and job["expected"]:
                need = round(job["frame_mb"] * max(0, job["expected"] - job["done"]) / 1024, 1)
            disk = {"drive": root.rstrip("/\\"), "free": round(free, 1), "need": need}
            if disk != job.get("disk"):
                job["disk"] = disk
                self.push(job)
            if need and need > free * 0.95 and now - self.disk_alerted.get(root + "#need", 0) > 6 * 3600:
                self.disk_alerted[root + "#need"] = now  # 남은 프레임을 다 저장하기에 모자람
                self.send(f"💾 저장 공간이 모자랄 것 같아요 · {self.pc}\n{root} 남은 {free:.1f}GB, 남은 프레임에 약 {need:.1f}GB 필요\n"
                          f"렌더링 중: {self.scene(job)}", level="warn", job=job, kind="disk")
            if limit and free < limit and now - self.disk_alerted.get(root, 0) > 6 * 3600:
                self.disk_alerted[root] = now
                self.send(f"💾 디스크 공간 부족 · {self.pc}\n{root} 남은 용량 {free:.1f}GB (기준 {limit}GB)\n"
                          f"렌더링 중: {self.scene(job)}", level="warn", job=job, kind="disk")

    def maybe_progress_msg(self, job):
        step, exp = self.alerts["progress_every_percent"], job["expected"]
        if not step or not exp or exp <= 1 or not job["start_notified"]:
            return
        mark = int(job["done"] * 100 / exp) // step * step
        if job["pct_sent"] < mark < 100:
            job["pct_sent"] = mark
            eta = self.eta(job)
            self.send(f"⏳ 렌더링 {mark}% · {self.pc}\n{self.scene(job)}\n{self.frames_str(job)} · "
                      f"경과 {mu.fmt_dur(time.time() - job['started'])}"
                      + (f" · 남은 시간 약 {mu.fmt_dur(eta)}" if eta else ""), job=job, kind="progress", mirror=False)

    # ------------------------------------------------------------ 명령
    def handle_commands(self):
        for n, cmd in self.outbox.poll_commands():
            c = cmd.strip().lower().split("@")[0]
            if c in ("/status", "status", "상태", "/상태", "렌더", "렌더링"):
                img = None
                for job in self.jobs.values():
                    src = self.latest_output(job)
                    if src:
                        img = mu.make_thumbnail(src, DATA / "thumbs")
                        break
                self.outbox.send(self.msg_status(), img, only=n)
            elif c in ("/help", "/start", "도움", "/도움"):
                self.outbox.send(HELP, only=n)

    # ------------------------------------------------------------ 문구
    def scene(self, job):
        label = APP_LABEL.get(job["app"], job["app"])
        name = mu.basename(job["scene"]) if job["scene"] else ""
        if job["app"] == "ae":
            comps = [i.get("name", "") for i in job.get("items", [])]
            comp = (comps[0] + (f" 외 {len(comps) - 1}개" if len(comps) > 1 else "")) if comps else ""
            return f"{label} · {name or '(저장 안 된 프로젝트)'}" + (f" · {comp}" if comp else "")
        cam = f" · 📷 {job['camera']}" if job.get("camera") else ""
        return f"{label}{' 대기열' if job.get('batch') else ''} · {name or '(저장 안 된 씬)'}{cam}"

    def out_dir(self, job):
        d = mu.dirname(job["outputs"][0]) if job["outputs"] else ""
        return d.replace("/", "\\") if d[1:2] == ":" else (d or "(파일 저장 안 함)")

    def avg_frame(self, job):
        if job["frame_secs"]:
            return statistics.mean(job["frame_secs"])
        return job["first_frame_sec"] or 0

    def eta(self, job):
        exp, done = job["expected"], job["done"]
        if not exp or exp <= 1 or done < 1:
            return None
        return self.avg_frame(job) * max(0, exp - done)

    def frames_str(self, job):
        exp, done = job["expected"], job["done"]
        if exp == 1:
            return "단일 이미지"
        if exp:
            return f"{done}/{exp} 프레임 ({int(done * 100 / exp)}%)"
        return f"{done} 프레임"

    def msg_start(self, job):
        exp = job["expected"]
        if exp == 1:
            frames = "단일 이미지"
        elif exp:
            frames = f"총 {exp}프레임" + (f" ({job['frames_desc']})" if job["frames_desc"] else "")
        else:
            frames = "프레임 수 확인 불가"
        r = f" · {job['renderer']}" if job.get("renderer") else ""
        msg = f"🎬 렌더링 시작 · {self.pc}\n{self.scene(job)}{r}\n{frames}\n출력: {self.out_dir(job)}"
        if job["app"] == "max" and not job["outputs"]:
            msg += "\n⚠️ 출력 파일 저장이 꺼져 있어요! 렌더링 결과가 파일로 남지 않습니다."
        return msg

    def msg_end(self, job, result, dur):
        stop_by = {"web": " (웹에서 종료)", "pc": " (PC에서 취소)"}.get(job.get("stop_by"), " (사용자)")
        head = {"ok": "✅ 렌더링 완료", "partial": "⏹️ 렌더링 중단됨 (원인 확인 필요)", "stopped": f"⏹️ 렌더링 중지됨{stop_by}",
                "error": "❌ 렌더링 오류", "crash": f"💥 {APP_LABEL.get(job['app'], '')}이(가) 렌더링 중에 종료됐어요 (크래시 의심)"}
        lines = [f"{head.get(result, '렌더링 종료')} · {self.pc}", self.scene(job)]
        if result == "ok":
            exp = job["expected"]
            detail = "단일 이미지" if exp == 1 else (f"{job['done']} 프레임" if job["done"] else "")
            avg = self.avg_frame(job)
            parts = [p for p in (detail, f"소요 {mu.fmt_dur(dur)}",
                                 f"프레임당 평균 {mu.fmt_dur(avg)}" if exp != 1 and avg else "") if p]
            lines.append(" · ".join(parts))
            lines.append(f"출력: {self.out_dir(job)}")
        else:
            lines.append(f"{self.frames_str(job)}까지 진행 · 경과 {mu.fmt_dur(dur)}")
            if result == "partial":
                lines.append("사용자 조작이나 오류 기록이 없어 원인을 알 수 없어요. PC를 확인해 주세요.")
            elif result == "stopped":
                lines.append("사용자가 멈춘 것으로 보여 오류로 치지 않았어요.")
            for r in job.get("results", []):
                if r.get("status") != "DONE":
                    lines.append(f"- {r.get('name')}: {r.get('status')}")
            if job.get("error"):
                lines.append(f"오류: {job['error'][:300]}")
            if result == "crash":
                lines.append("PC에서 프로그램 상태를 확인해 주세요.")
        return "\n".join(lines)

    def msg_status(self):
        now = time.time()
        lines = [f"📊 {self.pc} 렌더링 상황"]
        if not self.jobs:
            lines.append("지금 진행 중인 렌더링이 없어요.")
        for job in self.jobs.values():
            eta = self.eta(job)
            lines.append(f"• {self.scene(job)}\n  {self.frames_str(job)} · 경과 {mu.fmt_dur(now - job['started'])}"
                         + (f" · 남은 시간 약 {mu.fmt_dur(eta)}" if eta else "")
                         + ("\n  ⚠️ 멈춘 것 같아요" if job["warned"] else ""))
        if self.history:
            h = self.history[-1]
            icon = {"ok": "✅", "crash": "💥", "error": "❌"}.get(h.get("result"), "⏹️")
            lines.append(f"최근 종료: {icon} {self.scene(h)} ({mu.fmt_dur(now - h.get('ended', now))} 전)")
        return "\n".join(lines)

    # ------------------------------------------------------------ 정리
    def cleanup(self):
        now = time.time()
        if now - self._last_clean < 3600:
            return
        self._last_clean = now
        for folder, pattern in ((DATA / "thumbs", "thumb_*.jpg"), (self.spool, "thumb_*.jpg")):
            for f in folder.glob(pattern) if folder.exists() else []:
                if now - f.stat().st_mtime > 86400 and not any(m["image"] == str(f) for m in self.outbox.queue):
                    f.unlink(missing_ok=True)


# ---------------------------------------------------------------- 실행
def single_instance(wait=0):
    """에이전트가 두 번 실행돼 알림이 중복되지 않도록 막는다. wait 초 동안 다시 시도."""
    end = time.time() + wait
    while True:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 47831))
            return s
        except OSError:
            s.close()
            if time.time() >= end:
                return None
            time.sleep(0.5)


def cmd_test(cfg):
    ob = Outbox(build_notifiers(cfg, DATA))
    if not ob.notifiers:
        print("활성화된 알림 채널이 없습니다. config.toml 의 [notify] 를 확인하세요.")
        return 1
    pc = cfg.get("general", {}).get("pc_name") or socket.gethostname()
    ob.send(f"🔔 SID 렌더링봇 테스트 · {pc}\n알림이 정상적으로 연결됐어요!", mu.sample_image(DATA / "thumbs"))
    if ob.queue:
        print(f"전송 실패: {ob.last_error}")
        return 1
    print("테스트 메시지를 보냈습니다. 메신저를 확인해 주세요.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="SID Render Monitor")
    ap.add_argument("--config", default=str(APP_DIR / "config.toml"))
    ap.add_argument("--test", action="store_true", help="알림 테스트")
    ap.add_argument("--find-chat", action="store_true", help="텔레그램 chat_id 찾기")
    ap.add_argument("--setup-kakao", action="store_true", help="카카오톡 나에게 보내기 연결")
    ap.add_argument("--pair", metavar="CODE", help="웹 대시보드에서 받은 6자리 연결 코드로 이 PC 연결")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.exists() and not SETTINGS_FILE.exists():
        print(f"설정 파일이 없습니다: {cfg_path}\nconfig.example.toml 을 config.toml 로 복사한 뒤 값을 채워 주세요.")
        return 1
    cfg = load_config(cfg_path)
    DATA.mkdir(parents=True, exist_ok=True)

    if args.find_chat:
        from notifiers.telegram import find_chats
        token = cfg.get("notify", {}).get("telegram", {}).get("bot_token", "")
        if not token:
            print("config.toml 에 텔레그램 bot_token 을 먼저 입력하세요.")
            return 1
        chats = find_chats(token)
        if not chats:
            print("메시지가 없습니다. 텔레그램에서 봇(또는 봇이 있는 그룹)에 아무 메시지나 보낸 뒤 다시 실행하세요.")
        for cid, name in chats.items():
            print(f"chat_id = {cid}    ({name})")
        return 0
    if args.setup_kakao:
        from notifiers.kakao_me import setup
        setup(cfg.get("notify", {}).get("kakao_me", {}), DATA)
        return 0
    if args.pair:
        from cloud import pair
        url = cfg.get("cloud", {}).get("url", "")
        if not url:
            print("config.toml 의 [cloud] url 에 웹 대시보드 주소를 먼저 입력하세요.")
            return 1
        try:
            cred = pair(url, args.pair, DATA)
        except Exception as e:
            print(f"연결 실패: {e}")
            return 1
        print(f"연결 완료! 웹 대시보드에 '{cred.get('name')}' PC로 등록됐어요.")
        print("에이전트를 다시 시작하면 (트레이 → 종료 후 다시 실행, 또는 PC 재시작) 상태가 웹에 올라가요.")
        return 0
    if args.test:
        return cmd_test(cfg)

    lock = single_instance()
    if lock is None:
        print("에이전트가 이미 실행 중입니다.")
        return 0
    setup_logging()
    Monitor(cfg).run()


if __name__ == "__main__":
    sys.exit(main() or 0)
