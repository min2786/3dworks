# -*- coding: utf-8 -*-
"""SID 렌더 모니터 윈도우 앱 (SIDRenderMonitor.exe) 진입점.

  (인자 없음)          트레이 아이콘 + 렌더 감시 + 자동 업데이트
  --settings           설정 창
  --queue              렌더링 대기열 창
  --install-scripts    3ds Max·AE 스크립트 설치 (--ae-only, --quiet)
  --selftest FILE      빌드 점검용
"""
import argparse
import json
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import agent
import scripts_installer
import updater
from version import VERSION

log = logging.getLogger("sidrm.app")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SID Render Monitor"
CHECK_EVERY = 6 * 3600


def self_cmd(*args):
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, str(Path(__file__).resolve()), *args]


def mtime(p):
    try:
        return Path(p).stat().st_mtime
    except OSError:
        return 0


def low_priority():
    """렌더·작업 프로그램과 경쟁하지 않도록 CPU·디스크 우선순위를 낮춘다."""
    try:
        import psutil
        p = psutil.Process()
        if sys.platform == "win32":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            p.ionice(psutil.IOPRIO_LOW)
        else:
            p.nice(10)
    except Exception as e:
        log.debug("우선순위 조정 실패: %s", e)


# ---------------------------------------------------------------- 자동 실행 (레지스트리)
def autostart_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, " ".join(f'"{x}"' for x in self_cmd()))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def remove_legacy_autostart():
    """설치 프로그램 이전(파이썬 스크립트 시절) install_autostart.bat 이 만든 시작프로그램 VBS 를 지운다.
    그 폴더가 없어지면 Windows 로그인 때마다 '지정된 경로를 찾을 수 없습니다' 오류 창이 뜬다.
    지금은 레지스트리(HKCU Run)로 자동 실행한다."""
    if sys.platform != "win32":
        return
    p = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/SIDRenderMonitor.vbs"
    try:
        if p.exists():
            p.unlink()
            log.info("예전 시작프로그램 스크립트 삭제: %s", p)
    except OSError:
        log.warning("예전 시작프로그램 스크립트를 지우지 못했어요: %s", p)


# ---------------------------------------------------------------- 트레이 앱
class TrayApp:
    def __init__(self):
        self.monitor = None
        self.watch_sig = None
        self.icon = None
        self.update_info = None
        self.update_note = ""
        self.installing = False
        self._last_check = 0.0
        self._notified_version = None
        self._idle_since = None
        self._shown = (None, None, None)  # (아이콘 상태, 툴팁, 업데이트 여부) — 바뀔 때만 갱신
        from PIL import Image
        self.base_img = Image.open(scripts_installer.resource_dir() / "assets" / "tray.png").convert("RGBA")
        self._imgs = {}

    # -------------------------------------------------------- 감시
    def start_monitor(self):
        cfg = agent.load_config(agent.APP_DIR / "config.toml")
        m = agent.Monitor(cfg)
        threading.Thread(target=m.run, daemon=True).start()
        self.monitor = m
        self.watch_sig = self.signature()

    def signature(self):
        return (mtime(agent.SETTINGS_FILE), mtime(agent.APP_DIR / "config.toml"), mtime(agent.DATA / "cloud.json"))

    def restart_monitor(self):
        log.info("설정이 바뀌어 감시를 다시 시작합니다")
        if self.monitor:
            self.monitor.stop()
            time.sleep(self.monitor.poll + 0.5)
        self.start_monitor()

    def notify(self, text, title="SID 렌더 모니터"):
        try:
            self.icon.notify(text, title)
        except Exception:
            pass

    def send(self, text, level="info"):
        """텔레그램 + 웹 타임라인"""
        if self.monitor:
            self.monitor.send(text, level=level, kind="update")

    # -------------------------------------------------------- 상태 표시
    def state(self):
        m = self.monitor
        if not m:
            return "idle", "시작 중…"
        jobs = list(m.jobs.values())
        if not jobs:
            extra = ""
            if self.update_info:
                extra = f" · 새 버전 v{self.update_info['version']}"
            configured = m.outbox.notifiers or m.cloud.enabled
            return ("idle" if configured else "setup"), ("대기 중" if configured else "설정이 필요해요") + extra
        j = jobs[0]
        state = "warn" if j["warned"] else "run"
        return state, f"{m.scene(j)} · {m.frames_str(j)}"

    def image(self, state):
        if state not in self._imgs:
            from PIL import ImageDraw
            im = self.base_img.copy()
            color = {"run": "#ECE51C", "warn": "#F5A524", "setup": "#8A8A8A"}.get(state)
            if color:
                d = ImageDraw.Draw(im)
                d.ellipse((40, 40, 63, 63), fill=color, outline="#1E1E1E", width=3)
            self._imgs[state] = im
        return self._imgs[state]

    def status_text(self, _item=None):
        _, txt = self.state()
        return (txt if len(txt) < 60 else txt[:57] + "…")

    # -------------------------------------------------------- 메뉴 동작
    def open_dashboard(self, *_):
        m = self.monitor
        if m and m.cloud.enabled:
            jobs = list(m.jobs.values())
            webbrowser.open(m.cloud.job_url(jobs[0]["id"]) if jobs else m.cloud.url)
        else:
            self.open_settings()

    def open_settings(self, *_):
        subprocess.Popen(self_cmd("--settings"))

    def open_queue(self, *_):
        subprocess.Popen(self_cmd("--queue"))

    def bind_double_click(self):
        """아이콘 한 번 클릭은 아무 동작 없이, 두 번 클릭하면 웹 대시보드를 연다 (Windows)."""
        if sys.platform != "win32":
            return
        try:
            from pystray._util import win32
            orig = self.icon._on_notify

            def on_notify(wparam, lparam):
                if lparam == 0x0202:  # WM_LBUTTONUP: 한 번 클릭 → 무시
                    return 0
                if lparam == 0x0203:  # WM_LBUTTONDBLCLK
                    threading.Thread(target=self.open_dashboard, daemon=True).start()
                    return 0
                return orig(wparam, lparam)
            self.icon._message_handlers[win32.WM_NOTIFY] = on_notify
        except Exception:
            log.exception("트레이 더블클릭 설정 실패")

    def open_logs(self, *_):
        os.startfile(str(agent.DATA)) if sys.platform == "win32" else None

    def install_scripts(self, *_):
        def run():
            lines, need_admin = scripts_installer.install()
            self.notify("\n".join(lines)[:250], "스크립트 설치")
            if need_admin:
                scripts_installer.elevate(["--install-scripts", "--ae-only", "--quiet"])
        threading.Thread(target=run, daemon=True).start()

    def toggle_autostart(self, *_):
        set_autostart(not autostart_enabled())
        self.icon.update_menu()  # 체크 표시 갱신 (메뉴가 닫힌 뒤 호출됨)

    def check_update_manual(self, *_):
        threading.Thread(target=lambda: self.check_update(manual=True), daemon=True).start()

    def update_now(self, *_):
        if self.monitor and self.monitor.jobs:
            self.notify("렌더가 끝나면 설치할게요. (렌더 중에는 업데이트하지 않아요)", "업데이트 대기")
            self.update_note = "pending"
            return
        threading.Thread(target=self.install_update, daemon=True).start()

    def quit(self, *_):
        if self.monitor:
            self.monitor.stop()
            self.monitor.save_state()
        self.icon.stop()

    # -------------------------------------------------------- 업데이트
    def check_update(self, manual=False):
        st = agent.read_settings()
        mode = st.get("update_mode", "auto")
        if mode == "off" and not manual:
            return
        self._last_check = time.time()
        try:
            info = updater.latest()
        except Exception as e:
            log.warning("업데이트 확인 실패: %s", e)
            if manual:
                self.notify(f"업데이트 확인 실패: {e}")
            return
        if not updater.is_newer(info):
            self.update_info = None
            if manual:
                self.notify(f"최신 버전이에요 (v{VERSION}).")
            return
        self.update_info = info
        if self._notified_version != info["version"] or manual:
            self._notified_version = info["version"]
            how = "렌더가 없을 때 자동으로 설치해요." if mode == "auto" else "트레이 메뉴 '지금 업데이트'로 설치할 수 있어요."
            self.notify(f"새 버전 v{info['version']}이 나왔어요. {how}", "업데이트 알림")
            notes = updater.short_notes(info)
            self.send(f"🆕 SID 렌더 모니터 업데이트 · {self.monitor.pc if self.monitor else ''}\n"
                      f"v{VERSION} → v{info['version']}\n{how}" + (f"\n{notes}" if notes else ""), level="info")
        if mode == "auto":
            self.update_note = "pending"

    def install_update(self):
        if self.installing or not self.update_info:
            return
        self.installing = True
        lock = updater.InstallLock(agent.DATA / "updates")
        if not lock.acquire():
            self.notify("다른 창에서 이미 업데이트하고 있어요.", "업데이트")
            self.installing = False
            return
        try:
            info = updater.recheck()  # 누른 순간 최신 버전을 다시 확인 (지난 버전을 받지 않도록)
            if not info:
                self.update_info = None
                self.notify(f"이미 최신 버전이에요 (v{VERSION}).", "업데이트")
                lock.release()
                self.installing = False
                return
            self.update_info = info
            self.notify(f"v{info['version']} 내려받는 중…", "업데이트")
            path = updater.download(info, agent.DATA / "updates")
            self.send(f"⬆️ SID 렌더 모니터 업데이트 설치 · {self.monitor.pc}\nv{VERSION} → v{info['version']} "
                      f"(잠시 후 다시 실행돼요)", level="info")
            st = agent.read_settings()
            st["updating_from"] = VERSION
            agent.write_settings(st)
            time.sleep(3)  # 알림 전송 여유
            updater.run_installer(path)
            self.quit()
        except Exception as e:
            log.exception("업데이트 실패")
            self.notify(f"업데이트 실패: {e}", "업데이트")
            self.send(f"❌ 업데이트 실패 · {self.monitor.pc}\n{e}", level="warn")
            lock.release()
            self.installing = False

    def after_update_report(self):
        st = agent.read_settings()
        prev = st.pop("updating_from", None)
        if prev and prev != VERSION:
            agent.write_settings(st)
            self.send(f"✅ SID 렌더 모니터 업데이트 완료 · {self.monitor.pc}\nv{prev} → v{VERSION}", level="ok")
            self.notify(f"v{VERSION}으로 업데이트됐어요.")

    # -------------------------------------------------------- 주기 작업
    def loop(self):
        time.sleep(3)
        self.after_update_report()
        if not agent.SETTINGS_FILE.exists() and not (agent.APP_DIR / "config.toml").exists():
            self.open_settings()  # 처음 실행: 설정 창
        st = agent.read_settings()
        if st.pop("ae_scripts_pending", False):
            agent.write_settings(st)
            self.notify("After Effects 패널은 관리자 권한이 필요해요. 트레이 메뉴 > '3ds Max·AE 스크립트 설치'를 눌러 주세요.")
        self._last_check = time.time() - CHECK_EVERY + 60  # 시작 1분 뒤 첫 확인
        while True:
            try:
                if self.signature() != self.watch_sig:
                    self.restart_monitor()
                state, txt = self.state()
                title = f"SID 렌더 모니터 v{VERSION}\n{txt}"[:127]
                has_update = bool(self.update_info)
                old_state, old_title, old_upd = self._shown
                if state != old_state:
                    self.icon.icon = self.image(state)
                if title != old_title:
                    self.icon.title = title
                if has_update != old_upd:  # 메뉴는 '지금 업데이트' 항목이 생길 때만 다시 만든다 (열린 메뉴가 멈추지 않도록)
                    self.icon.update_menu()
                self._shown = (state, title, has_update)
                if time.time() - self._last_check >= CHECK_EVERY:
                    self.check_update()
                if self.update_note == "pending" and self.update_info and not self.installing:
                    busy = bool(self.monitor and self.monitor.jobs)
                    if busy:
                        self._idle_since = None
                    else:  # 렌더가 끝나고 2분 동안 새 렌더가 없으면 설치
                        self._idle_since = self._idle_since or time.time()
                        if time.time() - self._idle_since >= 120:
                            self.install_update()
            except Exception:
                log.exception("트레이 갱신 오류")
            time.sleep(3)

    def run(self):
        import pystray
        from pystray import Menu, MenuItem as Item
        # 상태(렌더 진행률)는 메뉴가 아니라 아이콘 위에 마우스를 올리면 나오는 툴팁에 표시한다
        menu = Menu(
            Item("웹 대시보드 열기  (아이콘 더블클릭)", self.open_dashboard, default=True),
            Item("렌더링 대기열…", self.open_queue),
            Item("설정…", self.open_settings),
            Item(lambda i: f"지금 업데이트 (v{self.update_info['version']})" if self.update_info else "업데이트",
                 self.update_now, visible=lambda i: bool(self.update_info)),
            Menu.SEPARATOR,
            Item("로그 폴더 열기", self.open_logs),
            Item("Windows 시작 시 자동 실행", self.toggle_autostart, checked=lambda i: autostart_enabled()),
            Menu.SEPARATOR,
            Item("종료", self.quit),
        )
        self.icon = pystray.Icon("SIDRenderMonitor", self.image("idle"), f"SID 렌더 모니터 v{VERSION}", menu)
        self.bind_double_click()
        self.start_monitor()
        threading.Thread(target=self.loop, daemon=True).start()
        self.icon.run()


# ---------------------------------------------------------------- 실행
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--settings", action="store_true")
    ap.add_argument("--queue", action="store_true")
    ap.add_argument("--install-scripts", action="store_true")
    ap.add_argument("--ae-only", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--selftest", metavar="FILE")
    args, _ = ap.parse_known_args()

    agent.APP_DIR.mkdir(parents=True, exist_ok=True)

    if args.selftest:
        import PIL, psutil, requests  # noqa: F401
        mods = ["PIL", "psutil", "requests"]
        if sys.platform == "win32":
            import pystray  # noqa: F401
            import winshot  # noqa: F401
            import windnd  # noqa: F401
            import queue_gui  # noqa: F401
            mods.append("pystray")
        import Imath, numpy, OpenEXR  # noqa: F401,E401
        mods.append("OpenEXR")
        res = scripts_installer.resource_dir()
        ok = all((res / p).exists() for p in ("max/SID_RenderNotify.ms", "max/SID_Output.ms",
                                              "max/SID_QueueScan.ms", "max/SID_QueueRender.ms",
                                              "ae/SID_Render_AE.jsx", "assets/tray.png"))
        Path(args.selftest).write_text(f"{'OK' if ok else 'MISSING_RESOURCES'} v{VERSION} {' '.join(mods)}\n",
                                       encoding="utf-8")
        return 0

    if args.install_scripts:
        remove_legacy_autostart()
        lines, need_admin = scripts_installer.install(max_=not args.ae_only, ae=True)
        agent.DATA.mkdir(parents=True, exist_ok=True)
        (agent.DATA / "scripts_install.log").write_text("\n".join(lines), encoding="utf-8")
        if need_admin:
            st = agent.read_settings()
            st["ae_scripts_pending"] = True
            agent.write_settings(st)
        return 0

    if args.queue:
        import queue_gui
        queue_gui.main()
        return 0

    if args.settings:
        import settings_gui
        settings_gui.main()
        return 0

    lock = agent.single_instance(wait=10)  # 업데이트 직후 이전 프로세스가 끝나길 잠시 기다림
    if lock is None:
        return 0
    agent.setup_logging()
    low_priority()
    log.info("SID 렌더 모니터 v%s 시작", VERSION)
    remove_legacy_autostart()
    TrayApp().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
