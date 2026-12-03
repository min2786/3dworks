# -*- coding: utf-8 -*-
"""웹 대시보드(3dworks Worker) 연동.

메인 루프를 막지 않도록 별도 스레드가 모아서 보낸다. 인터넷이 끊겨도 쌓아 두었다가 다시 보낸다.
"""
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

import monitor_utils as mu

log = logging.getLogger("sidrm.cloud")
from version import VERSION as AGENT_VERSION  # noqa: E402


def pair(url, code, data_dir):
    url = url.rstrip("/")
    r = requests.post(f"{url}/api/agent/pair", json={"code": str(code).strip(), "hostname": socket.gethostname()},
                      timeout=30)
    data = r.json()
    if r.status_code != 200:
        raise RuntimeError(data.get("error", r.text[:200]))
    cred = {"url": url, "pc_id": data["pc_id"], "token": data["token"], "name": data.get("name")}
    Path(data_dir, "cloud.json").write_text(json.dumps(cred), encoding="utf-8")
    return cred


class Cloud:
    def __init__(self, cfg, data_dir):
        c = cfg.get("cloud", {})
        self.data_dir = Path(data_dir)
        self.shot_minutes = float(c.get("screenshot_minutes", 5))
        self.render_shot_seconds = float(c.get("render_window_seconds", 60))  # 렌더 중 렌더 창 캡처 간격
        self.shot_kind = None
        cred = {}
        f = self.data_dir / "cloud.json"
        if f.exists():
            try:
                cred = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                pass
        self.url = (c.get("url") or cred.get("url") or "").rstrip("/")
        self.pc_id, self.token = cred.get("pc_id"), cred.get("token")
        self.enabled = bool(self.url and self.token)
        self.lock = threading.Lock()
        self.jobs, self.events, self.images, self.info = {}, [], {}, None
        self.commands, self.cmd_results = [], []
        self.queue_snap = None  # 렌더 대기열 요약 (바뀔 때만 보냄)
        self._last_poll = 0.0
        self.wake = threading.Event()
        self.stopped = False
        self._last_shot = 0.0
        self._shot_sig = None
        self._last_info = 0.0
        if self.enabled:
            log.info("웹 대시보드 연동: %s (PC %s)", self.url, self.pc_id)
            threading.Thread(target=self._run, daemon=True).start()
        elif c.get("url"):
            log.warning("웹 대시보드 주소는 있지만 PC 연결이 안 됐어요. start_agent.bat --pair <코드> 를 실행하세요.")

    # -------------------------------------------------------- 큐에 넣기 (메인 루프에서 호출)
    def job(self, snap):
        if not self.enabled:
            return
        with self.lock:
            self.jobs[snap["id"]] = snap
        self.wake.set()

    def event(self, job_id, level, kind, text):
        if not self.enabled:
            return
        lines = text.splitlines()
        with self.lock:
            self.events = (self.events + [{"job": job_id, "ts": time.time(), "level": level, "kind": kind,
                                           "title": lines[0] if lines else "", "body": "\n".join(lines[1:])}])[-500:]
        self.wake.set()

    def image(self, key, path, delete=False):
        if not self.enabled or not path or not os.path.exists(path):
            return
        with self.lock:
            self.images[key] = {"path": str(path), "delete": delete, "tries": 0}
        self.wake.set()

    def queue(self, snap):
        if not self.enabled:
            return
        with self.lock:
            self.queue_snap = snap
        self.wake.set()

    def take_commands(self):
        with self.lock:
            cmds, self.commands = self.commands, []
        return cmds

    def cmd_result(self, cmd_id, ok, message):
        if not self.enabled:
            return
        with self.lock:
            self.cmd_results.append({"id": cmd_id, "ok": bool(ok), "message": str(message)[:500]})
        self.wake.set()

    def job_url(self, job_id):
        return f"{self.url}/#/job/{self.pc_id}.{job_id}" if self.enabled else ""

    # -------------------------------------------------------- 주기 작업 (메인 루프에서 호출)
    def periodic(self, apps_alive, force_shot=False, render_pids=None):
        if not self.enabled:
            return
        now = time.time()
        if now - self._last_info >= 30:
            self._last_info = now
            info = system_info(apps_alive)
            info["shot_kind"] = self.shot_kind
            with self.lock:
                self.info = info
            self.wake.set()
        rendering = bool(render_pids) and self.render_shot_seconds > 0
        interval = self.render_shot_seconds if rendering else self.shot_minutes * 60
        if (rendering or self.shot_minutes > 0) and (force_shot or now - self._last_shot >= interval):
            self._last_shot = now
            self.screenshot(force_shot, render_pids if rendering else None)

    def screenshot(self, force=False, render_pids=None):
        """렌더 중이면 렌더 창(프레임 버퍼 + 진행 창)만, 아니면 전체 화면."""
        if sys.platform != "win32":
            return
        im, kind = None, "desktop"
        if render_pids:
            try:
                import winshot
                im = winshot.render_windows_shot(render_pids)
                if im is not None:
                    kind = "render"
            except Exception as e:
                log.debug("렌더 창 캡처 실패: %s", e)
        if im is None:
            if self.shot_minutes <= 0:
                return  # 전체 화면 캡처는 꺼 둠
            try:
                from PIL import ImageGrab
                im = ImageGrab.grab(all_screens=True).convert("RGB")
            except Exception as e:  # 화면 잠금, 원격 세션 끊김 등
                log.debug("스크린샷 실패: %s", e)
                return
        sig = list(im.resize((32, 18)).convert("L").getdata())
        changed = self._shot_sig is None or sum(abs(a - b) for a, b in zip(sig, self._shot_sig)) > 300
        if not changed and not force and kind == self.shot_kind and time.time() - getattr(self, "_shot_sent", 0) < 1800:
            return
        if kind != self.shot_kind:
            self.shot_kind = kind
            self._last_info = 0  # 다음 하트비트에 캡처 종류 반영
        self._shot_sig = sig
        self._shot_sent = time.time()
        im.thumbnail((1600, 1600))
        p = self.data_dir / "shot.jpg"
        im.save(p, "JPEG", quality=72)
        im.close()
        del im
        import gc
        gc.collect()  # 4K 다중 모니터 캡처 직후 메모리를 바로 돌려준다
        self.image("shot", p)

    # -------------------------------------------------------- 전송 스레드
    def _run(self):
        backoff = 2
        while not self.stopped:
            self.wake.wait(timeout=4)
            self.wake.clear()
            if time.time() - self._last_poll >= 4:  # 웹에서 보낸 원격 명령 확인
                self._last_poll = time.time()
                try:
                    r = requests.get(self.url + "/api/agent/poll", timeout=15,
                                     headers={"authorization": f"Bearer {self.token}"})
                    if r.status_code == 200:
                        cmds = r.json().get("commands", [])
                        if cmds:
                            log.info("원격 명령 수신: %s", [c["action"] for c in cmds])
                            with self.lock:
                                self.commands += cmds
                except Exception as e:
                    log.debug("명령 확인 실패: %s", e)
            with self.lock:
                jobs, events, info = list(self.jobs.values()), list(self.events), self.info
                results, qsnap = list(self.cmd_results), self.queue_snap
                self.jobs, self.events, self.info, self.cmd_results, self.queue_snap = {}, [], None, [], None
                images = dict(self.images)
            ok = True
            if jobs or events or info or results or qsnap or not hasattr(self, "_beat") or time.time() - self._beat > 30:
                try:
                    self._post("/api/agent/sync", {"info": info, "jobs": jobs, "events": events,
                                                   "cmd_results": results, "queue": qsnap})
                    self._beat = time.time()
                except Exception as e:
                    ok = False
                    log.warning("웹 전송 실패, 나중에 다시 보냄: %s", e)
                    with self.lock:  # 더 새것이 없으면 되돌려 놓기
                        for j in jobs:
                            self.jobs.setdefault(j["id"], j)
                        self.events = (events + self.events)[-500:]
                        self.cmd_results = results + self.cmd_results
                        if self.info is None:
                            self.info = info
                        if self.queue_snap is None:
                            self.queue_snap = qsnap
            for key, it in images.items():
                try:
                    with open(it["path"], "rb") as f:
                        data = f.read()
                    r = requests.put(f"{self.url}/api/agent/image", params={"key": key}, data=data, timeout=60,
                                     headers={"authorization": f"Bearer {self.token}",
                                              "content-type": "image/webp" if it["path"].endswith(".webp")
                                              else "image/jpeg"})
                    if r.status_code >= 300:
                        raise RuntimeError(f"HTTP {r.status_code} {r.text[:100]}")
                    with self.lock:
                        if self.images.get(key) is it:
                            self.images.pop(key)
                    if it["delete"]:
                        Path(it["path"]).unlink(missing_ok=True)
                except FileNotFoundError:
                    with self.lock:
                        self.images.pop(key, None)
                except Exception as e:
                    ok = False
                    it["tries"] += 1
                    if it["tries"] > 20:
                        with self.lock:
                            self.images.pop(key, None)
                    log.warning("이미지 전송 실패(%s): %s", key, e)
            if ok:
                backoff = 2
            else:
                time.sleep(backoff)
                backoff = min(60, backoff * 2)

    def _post(self, path, body):
        r = requests.post(self.url + path, json=body, timeout=30,
                          headers={"authorization": f"Bearer {self.token}"})
        if r.status_code == 401:
            raise RuntimeError("인증 실패: 웹에서 PC가 삭제됐을 수 있어요. 다시 --pair 해 주세요.")
        if r.status_code >= 300:
            raise RuntimeError(f"HTTP {r.status_code} {r.text[:200]}")
        return r.json()


# ------------------------------------------------------------ 시스템 정보
_gpu_cache = {"t": 0, "v": []}


def system_info(apps_alive):
    info = {"hostname": socket.gethostname(), "agent": AGENT_VERSION, "apps": apps_alive}
    if mu.psutil:
        ps = mu.psutil
        info["cpu"] = ps.cpu_percent(None)
        vm = ps.virtual_memory()
        info["ram"] = {"used": round(vm.used / 1024 ** 3), "total": round(vm.total / 1024 ** 3)}
        disks = []
        for part in ps.disk_partitions(all=False):
            if sys.platform == "win32" and ("cdrom" in part.opts or not part.fstype):
                continue
            try:
                u = ps.disk_usage(part.mountpoint)
            except OSError:
                continue
            if u.total < 1024 ** 3:
                continue
            disks.append({"drive": part.mountpoint.rstrip("\\/") or part.mountpoint,
                          "free": round(u.free / 1024 ** 3, 1), "total": round(u.total / 1024 ** 3, 1)})
        info["disks"] = disks[:6]
    info["gpus"] = gpu_info()
    return info


def gpu_info():
    if time.time() - _gpu_cache["t"] < 25:
        return _gpu_cache["v"]
    _gpu_cache["t"] = time.time()
    exe = shutil.which("nvidia-smi")
    out = []
    if exe:
        try:
            flags = 0x08000000 if sys.platform == "win32" else 0
            res = subprocess.run([exe, "--query-gpu=name,utilization.gpu,temperature.gpu",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                                 creationflags=flags)
            for line in res.stdout.strip().splitlines():
                name, util, temp = [x.strip() for x in line.split(",")]
                out.append({"name": name, "util": int(float(util)), "temp": int(float(temp))})
        except Exception:
            pass
    _gpu_cache["v"] = out
    return out
