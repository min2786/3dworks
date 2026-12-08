# -*- coding: utf-8 -*-
"""SID 렌더 모니터 설정 창 (tkinter). 트레이 앱과 별도 프로세스로 실행된다.

저장하면 settings.json 이 바뀌고, 트레이 앱이 이를 감지해 감시를 다시 시작한다.
"""
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import agent
import scripts_installer
import updater
from version import VERSION

BG, SURF, SURF2, LINE = "#1E1E1E", "#262626", "#2F2F2F", "#3A3A3A"
TEXT, DIM, LIME, YELLOW, WARN, ERR = "#F2F2F2", "#A3A3A3", "#B5D334", "#ECE51C", "#F5A524", "#E5484D"
FONT = ("Malgun Gothic", 10)
FONT_B = ("Malgun Gothic", 10, "bold")
FONT_H = ("Malgun Gothic", 12, "bold")
DEFAULT_URL = "https://3dworks.min-d85.workers.dev"


def asset(name):
    return Path(scripts_installer.resource_dir()) / "assets" / name


class SettingsApp:
    def __init__(self, root):
        self.root = root
        self.st = agent.read_settings()
        root.title("SID 렌더 모니터 설정")
        root.configure(bg=BG)
        root.resizable(False, False)
        try:
            root.iconbitmap(str(asset("sid.ico")))
        except Exception:
            pass
        self.style()
        self.build()

    # ------------------------------------------------------------ 스타일
    def style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=TEXT, font=FONT, fieldbackground=SURF2, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, insertcolor=TEXT)
        s.configure("Card.TFrame", background=SURF)
        s.configure("Card.TLabel", background=SURF, foreground=TEXT)
        s.configure("Dim.TLabel", background=SURF, foreground=DIM)
        s.configure("H.TLabel", background=SURF, foreground=TEXT, font=FONT_H)
        s.configure("TEntry", fieldbackground=SURF2, foreground=TEXT, padding=6)
        s.configure("TSpinbox", fieldbackground=SURF2, foreground=TEXT, arrowcolor=TEXT, padding=4)
        s.configure("Card.TCheckbutton", background=SURF, foreground=TEXT, indicatorbackground=SURF2,
                    indicatorcolor=SURF2)
        s.map("Card.TCheckbutton", indicatorcolor=[("selected", LIME)], background=[("active", SURF)])
        s.configure("Card.TRadiobutton", background=SURF, foreground=TEXT, indicatorbackground=SURF2,
                    indicatorcolor=SURF2)
        s.map("Card.TRadiobutton", indicatorcolor=[("selected", LIME)], background=[("active", SURF)])
        s.configure("Lime.TButton", background=LIME, foreground="#1B1B1B", font=FONT_B, borderwidth=0, padding=(16, 7))
        s.map("Lime.TButton", background=[("active", "#C5E04A"), ("disabled", "#5A6420")])
        s.configure("Lime.Horizontal.TProgressbar", troughcolor=SURF2, background=LIME, bordercolor=SURF2,
                    lightcolor=LIME, darkcolor=LIME, thickness=10)
        s.configure("Ghost.TButton", background=SURF2, foreground=TEXT, borderwidth=0, padding=(12, 6))
        s.map("Ghost.TButton", background=[("active", "#3A3A3A")])

    def toggle_opts(self):
        return dict(bg=SURF, fg=TEXT, activebackground=SURF, activeforeground=TEXT, selectcolor=SURF2,
                    font=FONT, highlightthickness=0, bd=0, cursor="hand2")

    def card(self, parent, title):
        f = ttk.Frame(parent, style="Card.TFrame", padding=(16, 9))
        f.pack(fill="x", pady=(0, 8))
        ttk.Label(f, text=title, style="H.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
        f.columnconfigure(1, weight=1)
        return f

    def row(self, f, r, label, widget, extra=None):
        ttk.Label(f, text=label, style="Dim.TLabel", width=12).grid(row=r, column=0, sticky="w", pady=3)
        widget.grid(row=r, column=1, sticky="ew", pady=3)
        if extra is not None:
            extra.grid(row=r, column=2, sticky="e", padx=(8, 0), pady=4)

    def note(self, f, r, var, color=DIM):
        lbl = tk.Label(f, textvariable=var, bg=SURF, fg=color, font=("Malgun Gothic", 9), justify="left",
                       anchor="w", wraplength=460)
        lbl.grid(row=r, column=0, columnspan=3, sticky="w")
        return lbl

    # ------------------------------------------------------------ 화면
    def build(self):
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=18, pady=(16, 10))
        try:
            self.img_mark = tk.PhotoImage(file=str(asset("mark_56.png")))
            self.img_word = tk.PhotoImage(file=str(asset("wordmark_26.png")))
            tk.Label(head, image=self.img_mark, bg=BG).pack(side="left")
            tk.Label(head, image=self.img_word, bg=BG).pack(side="left", padx=(8, 12))
        except Exception:
            pass
        tk.Label(head, text="렌더 모니터 설정", bg=BG, fg=TEXT, font=("Malgun Gothic", 14, "bold")).pack(side="left")
        tk.Label(head, text=f"v{VERSION}", bg=BG, fg=DIM, font=FONT).pack(side="right")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", padx=18)
        st = self.st

        # PC
        f = self.card(body, "이 PC")
        self.v_name = tk.StringVar(value=st.get("pc_name", ""))
        self.row(f, 1, "PC 이름", ttk.Entry(f, textvariable=self.v_name, width=40))

        # 웹 대시보드
        f = self.card(body, "웹 대시보드")
        self.v_url = tk.StringVar(value=st.get("cloud_url") or DEFAULT_URL)
        self.v_code = tk.StringVar()
        self.v_cloud = tk.StringVar()
        self.row(f, 1, "주소", ttk.Entry(f, textvariable=self.v_url))
        self.row(f, 2, "연결 코드", ttk.Entry(f, textvariable=self.v_code),
                 ttk.Button(f, text="연결", style="Lime.TButton", command=self.pair))
        self.cloud_lbl = self.note(f, 3, self.v_cloud)
        self.refresh_cloud()

        # 텔레그램
        f = self.card(body, "텔레그램 알림")
        self.v_token = tk.StringVar(value=st.get("telegram_token", ""))
        self.v_chat = tk.StringVar(value=st.get("telegram_chat", ""))
        self.v_tg = tk.StringVar(value="웹 대시보드 › 설정 › 알림에서 관리하고 있어요. 그쪽 설정이 여기보다 우선해요."
                                 if st.get("web_notify") else "봇 토큰은 텔레그램 @BotFather 에서 받아요. "
                                 "웹 대시보드 › 설정 › 알림에서도 설정할 수 있어요.")
        self.row(f, 1, "봇 토큰", ttk.Entry(f, textvariable=self.v_token, show="•"))
        self.row(f, 2, "Chat ID", ttk.Entry(f, textvariable=self.v_chat),
                 ttk.Button(f, text="찾기", style="Ghost.TButton", command=self.find_chat))
        btns = tk.Frame(f, bg=SURF)
        btns.grid(row=3, column=1, columnspan=2, sticky="e", pady=(4, 0))
        ttk.Button(btns, text="테스트 메시지 보내기", style="Ghost.TButton", command=self.test_tg).pack(side="right")
        self.note(f, 4, self.v_tg)

        # 렌더
        f = self.card(body, "렌더 감시")
        self.v_shot = tk.IntVar(value=int(st.get("render_shot_seconds", 60)))
        self.v_gpu = tk.BooleanVar(value=bool(st.get("gpu_render", False)))
        self.row(f, 1, "렌더 창 캡처", ttk.Spinbox(f, from_=0, to=600, increment=15, textvariable=self.v_shot, width=6),
                 ttk.Label(f, text="초마다 (0 = 끔 · 렌더 중일 때만)", style="Dim.TLabel"))
        tk.Checkbutton(f, text="V-Ray GPU 렌더를 주로 사용 (CPU 멈춤 감지 끄기)", variable=self.v_gpu,
                       **self.toggle_opts()).grid(row=2, column=0, columnspan=3, sticky="w", pady=4)
        self.v_scripts = tk.StringVar(value="3ds Max 시작 스크립트와 After Effects 패널을 설치해요.")
        ttk.Button(f, text="3ds Max·AE 스크립트 설치", style="Ghost.TButton",
                   command=self.install_scripts).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 2))
        self.note(f, 4, self.v_scripts)

        # 업데이트
        f = self.card(body, "업데이트")
        self.v_mode = tk.StringVar(value=st.get("update_mode", "auto"))
        modes = tk.Frame(f, bg=SURF)
        modes.grid(row=1, column=0, columnspan=3, sticky="w")
        for val, txt in (("auto", "자동 설치 (렌더가 없을 때)"), ("notify", "알림만"), ("off", "끄기")):
            tk.Radiobutton(modes, text=txt, value=val, variable=self.v_mode,
                           **self.toggle_opts()).pack(side="left", padx=(0, 14))
        self.v_upd = tk.StringVar(value=f"현재 버전 v{VERSION}")
        ubtns = tk.Frame(f, bg=SURF)
        ubtns.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Button(ubtns, text="업데이트 확인", style="Ghost.TButton", command=self.check_update).pack(side="left")
        self.btn_update = ttk.Button(ubtns, text="지금 업데이트", style="Lime.TButton", command=self.do_update,
                                     state="disabled")
        self.btn_update.pack(side="left", padx=(8, 0))
        self.v_prog = tk.DoubleVar(value=0)
        self.prog = ttk.Progressbar(f, variable=self.v_prog, maximum=100, style="Lime.Horizontal.TProgressbar")
        self.prog.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 2))
        self.prog.grid_remove()  # 내려받을 때만 보임
        self.note(f, 4, self.v_upd)
        self.update_info = None
        self.root.after(400, lambda: self.check_update(silent=True))  # 창을 열면 바로 확인

        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=18, pady=(4, 16))
        self.v_saved = tk.StringVar()
        tk.Label(foot, textvariable=self.v_saved, bg=BG, fg=LIME, font=FONT).pack(side="left")
        ttk.Button(foot, text="닫기", style="Ghost.TButton", command=self.root.destroy).pack(side="right")
        ttk.Button(foot, text="저장", style="Lime.TButton", command=self.save).pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------ 동작
    def values(self):
        return {**self.st, "pc_name": self.v_name.get().strip(), "cloud_url": self.v_url.get().strip().rstrip("/"),
                "telegram_token": self.v_token.get().strip(), "telegram_chat": self.v_chat.get().strip(),
                "render_shot_seconds": max(0, int(self.v_shot.get() or 0)), "gpu_render": bool(self.v_gpu.get()),
                "update_mode": self.v_mode.get()}

    def save(self):
        self.st = self.values()
        agent.write_settings(self.st)
        self.v_saved.set("저장했어요. 바로 적용돼요.")

    def bg(self, work, done):
        """오래 걸리는 작업은 스레드에서, 결과는 화면 스레드에서."""
        def run():
            try:
                res = work()
                self.root.after(0, lambda: done(res, None))
            except Exception as e:  # noqa: BLE001
                self.root.after(0, lambda e=e: done(None, e))
        threading.Thread(target=run, daemon=True).start()

    def refresh_cloud(self):
        import json
        f = agent.DATA / "cloud.json"
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            self.v_cloud.set(f"✔ 연결됨: '{c.get('name')}' ({c.get('url')})")
            self.cloud_lbl.configure(fg=LIME)
        except Exception:
            self.v_cloud.set("연결 안 됨 · 웹 대시보드에서 '+ PC 추가'를 눌러 받은 6자리 코드를 입력하세요.")
            self.cloud_lbl.configure(fg=DIM)

    def pair(self):
        import cloud
        url, code = self.v_url.get().strip(), self.v_code.get().strip()
        if not url or not code:
            self.v_cloud.set("주소와 연결 코드를 입력하세요.")
            return
        self.v_cloud.set("연결 중…")

        def done(res, err):
            if err:
                self.v_cloud.set(f"연결 실패: {err}")
                self.cloud_lbl.configure(fg=ERR)
            else:
                self.v_code.set("")
                self.save()
                self.refresh_cloud()
        agent.DATA.mkdir(parents=True, exist_ok=True)
        self.bg(lambda: cloud.pair(url, code, agent.DATA), done)

    def find_chat(self):
        from notifiers.telegram import find_chats
        token = self.v_token.get().strip()
        if not token:
            self.v_tg.set("봇 토큰을 먼저 입력하세요.")
            return
        self.v_tg.set("찾는 중…")

        def done(res, err):
            if err:
                self.v_tg.set(f"실패: {err}")
            elif not res:
                self.v_tg.set("대화가 없어요. 텔레그램에서 봇에게 아무 메시지나 보낸 뒤 다시 누르세요.")
            else:
                cid, name = list(res.items())[-1]
                self.v_chat.set(str(cid))
                self.v_tg.set(f"찾았어요: {name}" + (f" (외 {len(res) - 1}개)" if len(res) > 1 else ""))
        self.bg(lambda: find_chats(token), done)

    def test_tg(self):
        from notifiers.telegram import TelegramNotifier
        token, chat = self.v_token.get().strip(), self.v_chat.get().strip()
        self.v_tg.set("보내는 중…")
        name = self.v_name.get().strip() or "이 PC"

        def done(res, err):
            self.v_tg.set(f"실패: {err}" if err else "보냈어요! 텔레그램을 확인하세요.")
        self.bg(lambda: TelegramNotifier({"bot_token": token, "chat_id": chat}, agent.DATA).send(
            f"🔔 SID 렌더봇 테스트 · {name}\n알림이 정상적으로 연결됐어요!"), done)

    def install_scripts(self):
        self.v_scripts.set("설치 중…")

        def done(res, err):
            if err:
                self.v_scripts.set(f"실패: {err}")
                return
            lines, need_admin = res
            msg = "\n".join(lines)
            if need_admin:
                msg += "\n→ 관리자 권한으로 After Effects 패널을 설치할게요 (확인 창이 떠요)."
                scripts_installer.elevate(["--install-scripts", "--ae-only", "--quiet"])
            self.v_scripts.set(msg)
        self.bg(lambda: scripts_installer.install(), done)

    def check_update(self, silent=False):
        self.v_upd.set("업데이트 확인 중…")

        def done(info, err):
            if err:
                self.v_upd.set(f"현재 버전 v{VERSION} · 확인 실패: {err}" if not silent else f"현재 버전 v{VERSION}")
            elif updater.is_newer(info):
                self.update_info = info
                self.btn_update.configure(state="normal", text=f"v{info['version']}로 업데이트")
                self.v_upd.set(f"새 버전 v{info['version']}이 있어요 (현재 v{VERSION}).\n{updater.short_notes(info)}")
            else:
                self.btn_update.configure(state="disabled", text="지금 업데이트")
                self.v_upd.set(f"최신 버전이에요 (v{VERSION}).")
        self.bg(updater.latest, done)

    def rendering_now(self):
        import json
        try:
            st = json.loads((agent.DATA / "state.json").read_text(encoding="utf-8"))
            return bool(st.get("jobs"))
        except Exception:
            return False

    def do_update(self):
        from tkinter import messagebox
        info = self.update_info
        if not info:
            return
        if self.rendering_now() and not messagebox.askyesno(
                "렌더 중", "지금 렌더가 진행 중이에요.\n업데이트하는 1~2분 동안 렌더 감시·알림이 잠시 멈춰요 "
                         "(렌더 자체는 계속돼요).\n\n지금 업데이트할까요?", parent=self.root):
            return
        self.btn_update.configure(state="disabled")
        self.prog.grid()
        self.v_prog.set(0)
        self.v_upd.set("최신 버전을 다시 확인하는 중…")
        cur = {"info": info}
        lock = updater.InstallLock(agent.DATA / "updates")

        def progress(got, total):
            pct = got * 100 / total if total else 0
            ver, mb = cur["info"]["version"], cur["info"].get("size", 0) / 1024 / 1024
            self.root.after(0, lambda: (self.v_prog.set(pct), self.v_upd.set(
                f"v{ver} 내려받는 중… {pct:.0f}% ({got / 1024 / 1024:.1f}/{mb:.1f}MB)")))

        def work():
            if not lock.acquire():
                raise RuntimeError("트레이에서 이미 업데이트하고 있어요. 잠시 뒤 자동으로 다시 실행돼요.")
            try:
                fresh = updater.recheck()  # 누른 순간 최신 버전을 다시 확인 (지난 버전을 받지 않도록)
                if not fresh:
                    lock.release()
                    return None
                cur["info"] = fresh
                return updater.download(fresh, agent.DATA / "updates", progress)
            except Exception:
                lock.release()
                raise

        def done(path, err):
            if err or not path:
                self.prog.grid_remove()
                self.btn_update.configure(state="normal" if err else "disabled")
                self.v_upd.set(f"업데이트 실패: {err}" if err else f"이미 최신 버전이에요 (v{VERSION})")
                return
            self.v_prog.set(100)
            self.v_upd.set(f"v{cur['info']['version']} 설치하는 중… 잠시 후 SID 렌더 모니터가 다시 실행돼요.")
            st = agent.read_settings()
            st["updating_from"] = VERSION  # 다시 실행되면 '업데이트 완료' 알림
            agent.write_settings(st)
            updater.run_installer(path)
            self.root.after(2500, self.root.destroy)
        self.bg(work, done)

def main():
    root = tk.Tk()
    SettingsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
