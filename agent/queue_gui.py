# -*- coding: utf-8 -*-
"""SID 렌더 대기열 창 (tkinter). 트레이 앱과 별도 프로세스(--queue)로 실행된다.

queue.json 을 고치면 에이전트가 2초 안에 읽어 사전 점검·렌더를 진행한다.
"""
import json
import os
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import agent
import queue_core as qc
from settings_gui import BG, DIM, ERR, FONT, FONT_B, FONT_H, LIME, LINE, SURF, SURF2, TEXT, WARN, YELLOW, asset

COLS = ("status", "name", "path", "frames", "output", "camera")
HEAD = {"#0": "우선순위", "status": "상태", "name": "파일이름", "path": "파일경로", "frames": "프레임",
        "output": "저장경로", "camera": "카메라이름"}
WIDTH = {"#0": 80, "status": 200, "name": 170, "path": 200, "frames": 120, "output": 260, "camera": 120}
TASK_ICON = {"waiting": "⏳ 대기", "rendering": "▶ 렌더 중", "done": "✅ 완료", "failed": "❌ 실패",
             "skipped": "⏭ 건너뜀", "stopped": "⏹ 중지됨"}


class QueueApp:
    def __init__(self, root):
        self.root = root
        self.store = qc.QueueStore(agent.APP_DIR)
        self.q = self.store.load()
        self.version = None
        self.editor = None
        root.title("SID 렌더 대기열")
        root.configure(bg=BG)
        root.geometry("1180x640")
        root.minsize(900, 480)
        try:
            root.iconbitmap(str(asset("sid.ico")))
        except Exception:
            pass
        self.style()
        self.build()
        self.refresh(force=True)
        self.root.after(1500, self.poll)

    # ------------------------------------------------------------ 스타일
    def style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=TEXT, font=FONT, fieldbackground=SURF2, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, insertcolor=TEXT)
        s.configure("Treeview", background=SURF, fieldbackground=SURF, foreground=TEXT, rowheight=28, borderwidth=0)
        s.map("Treeview", background=[("selected", "#3D4520")], foreground=[("selected", TEXT)])
        s.configure("Treeview.Heading", background=SURF2, foreground=DIM, font=FONT_B, relief="flat", padding=6)
        s.map("Treeview.Heading", background=[("active", "#3A3A3A")])
        s.configure("Card.TFrame", background=SURF)
        s.configure("Card.TLabel", background=SURF, foreground=TEXT)
        s.configure("Dim.TLabel", background=BG, foreground=DIM)
        s.configure("H.TLabel", background=BG, foreground=TEXT, font=FONT_H)
        s.configure("Lime.TButton", background=LIME, foreground="#1B1B1B", font=FONT_B, borderwidth=0, padding=(18, 8))
        s.map("Lime.TButton", background=[("active", "#C5E04A"), ("disabled", "#5A6420")])
        s.configure("Ghost.TButton", background=SURF2, foreground=TEXT, borderwidth=0, padding=(12, 6))
        s.map("Ghost.TButton", background=[("active", "#3A3A3A")])
        s.configure("Card.TRadiobutton", background=SURF, foreground=TEXT, indicatorbackground=SURF2,
                    indicatorcolor=SURF2)
        s.map("Card.TRadiobutton", indicatorcolor=[("selected", LIME)], background=[("active", SURF)])
        s.configure("TEntry", fieldbackground=SURF2, foreground=TEXT, padding=4)
        s.configure("TCombobox", fieldbackground=SURF2, foreground=TEXT, arrowcolor=TEXT)

    # ------------------------------------------------------------ 화면
    def build(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 6))
        bar = tk.Frame(top, bg=YELLOW, width=4, height=26)
        bar.pack(side="left", padx=(0, 10))
        ttk.Label(top, text="렌더 대기열", style="H.TLabel").pack(side="left")
        self.state_var = tk.StringVar()
        self.state_lbl = tk.Label(top, textvariable=self.state_var, bg=BG, fg=DIM, font=FONT)
        self.state_lbl.pack(side="left", padx=12)

        tools = tk.Frame(self.root, bg=BG)
        tools.pack(fill="x", padx=16, pady=(0, 8))
        for text, cmd in (("+ 파일 추가", self.add), ("제거", self.remove), ("▲", lambda: self.move(-1)),
                          ("▼", lambda: self.move(1)), ("다시 점검", self.rescan), ("완료 항목 정리", self.clear_done)):
            ttk.Button(tools, text=text, style="Ghost.TButton", command=cmd).pack(side="left", padx=(0, 6))
        tk.Label(tools, text="셀을 더블클릭하면 고칠 수 있어요 · 체크(☑)된 카메라만 렌더해요", bg=BG, fg=DIM,
                 font=FONT).pack(side="right")

        wrap = tk.Frame(self.root, bg=LINE)
        wrap.pack(fill="both", expand=True, padx=16)
        self.tree = ttk.Treeview(wrap, columns=COLS, selectmode="browse")
        for c in ("#0",) + COLS:
            self.tree.heading(c, text=HEAD[c], anchor="w")
            self.tree.column(c, width=WIDTH[c], minwidth=60, stretch=c in ("path", "output"), anchor="w")
        ys = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        ys.pack(side="right", fill="y")
        self.tree.tag_configure("file", font=FONT_B)
        self.tree.tag_configure("off", foreground="#6B6B6B")
        self.tree.tag_configure("warn", foreground=WARN)
        self.tree.tag_configure("bad", foreground=ERR)
        self.tree.tag_configure("run", foreground=LIME)
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<Button-3>", self.on_menu)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        self.tree.bind("<Delete>", lambda e: self.remove())

        self.detail = tk.StringVar()
        tk.Label(self.root, textvariable=self.detail, bg=BG, fg=DIM, font=FONT, anchor="w", justify="left",
                 wraplength=1100).pack(fill="x", padx=18, pady=(6, 4))

        opts = ttk.Frame(self.root, style="Card.TFrame", padding=(14, 10))
        opts.pack(fill="x", padx=16, pady=(2, 8))
        self.exists = tk.StringVar(value=self.q["defaults"].get("exists", "backup"))
        self.on_fail = tk.StringVar(value=self.q["defaults"].get("on_fail", "skip"))
        self.sched = tk.StringVar(value=self.q["schedule"].get("mode", "now"))
        self.s_start = tk.StringVar(value=self.q["schedule"].get("start", "19:00"))
        self.s_end = tk.StringVar(value=self.q["schedule"].get("end", "09:00"))
        r = 0
        for label, var, choices in (("기존 파일이 있으면", self.exists, qc.EXISTS), ("문제가 생기면", self.on_fail, qc.ON_FAIL)):
            ttk.Label(opts, text=label, style="Card.TLabel", width=14).grid(row=r, column=0, sticky="w", pady=2)
            for k, (key, text) in enumerate(choices.items()):
                self.pill(opts, text, key, var).grid(row=r, column=1 + k, sticky="w", padx=(0, 8), pady=2)
            r += 1
        ttk.Label(opts, text="렌더 시간", style="Card.TLabel", width=14).grid(row=r, column=0, sticky="w", pady=2)
        self.pill(opts, "바로 시작", "now", self.sched).grid(row=r, column=1, sticky="w", padx=(0, 8), pady=2)
        self.pill(opts, "예약 시간대에만", "window", self.sched).grid(row=r, column=2, sticky="w", padx=(0, 8), pady=2)
        tf = tk.Frame(opts, bg=SURF)
        tf.grid(row=r, column=3, sticky="w")
        for var in (self.s_start, self.s_end):
            e = ttk.Entry(tf, textvariable=var, width=6)
            e.pack(side="left")
            e.bind("<FocusOut>", lambda ev: self.save_opts())
            if var is self.s_start:
                tk.Label(tf, text=" ~ ", bg=SURF, fg=DIM, font=FONT).pack(side="left")
        tk.Label(opts, text="(예: 19:00 ~ 09:00 · 퇴근 후 밤사이)", bg=SURF, fg=DIM, font=FONT).grid(
            row=r, column=4, sticky="w", padx=8)

        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="x", padx=16, pady=(0, 14))
        self.go_btn = ttk.Button(bottom, text="설정 완료 · 대기열 시작", style="Lime.TButton", command=self.go)
        self.go_btn.pack(side="right")
        self.pause_btn = ttk.Button(bottom, text="일시정지", style="Ghost.TButton", command=self.pause)
        self.pause_btn.pack(side="right", padx=8)
        tk.Label(bottom, text="렌더는 화면 없이 백그라운드(3dsmaxbatch)로, 항상 마지막으로 저장된 파일로 해요. "
                              "Max 에서 작업은 계속하셔도 돼요.", bg=BG, fg=DIM, font=FONT).pack(side="left")

    def pill(self, parent, text, value, var):
        """선택하면 라임 테두리로 표시되는 버튼형 선택지"""
        return tk.Radiobutton(parent, text=text, value=value, variable=var, command=self.save_opts, indicatoron=False,
                              bg=SURF2, fg=DIM, selectcolor="#3D4520", activebackground="#3A3A3A",
                              activeforeground=TEXT, font=FONT, bd=0, relief="flat", padx=12, pady=4,
                              highlightthickness=0, cursor="hand2", offrelief="flat")

    # ------------------------------------------------------------ 데이터 → 화면
    def poll(self):
        try:
            self.refresh()
        finally:
            self.root.after(1500, self.poll)

    def progress_of(self):
        try:
            s = json.loads((agent.DATA / "state.json").read_text(encoding="utf-8"))
            return {j["id"]: (j.get("done", 0), j.get("expected")) for j in s.get("jobs", {}).values()}
        except Exception:
            return {}

    def refresh(self, force=False):
        if self.editor is not None:
            return
        q = self.store.load()
        prog = self.progress_of()
        sig = (q.get("version"), json.dumps(prog))
        if not force and sig == self.version:
            return
        self.version, self.q = sig, q
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for n, f in enumerate(sorted(q["files"], key=lambda x: x.get("order", 0)), 1):
            summary, warns = qc.check_summary(f.get("scan"))
            exists = os.path.exists(f["path"])
            tag = "bad" if f["scan"].get("status") == "failed" or not exists else "warn" if warns else ""
            self.tree.insert("", "end", iid=f["id"], text=f"  {n}", open=True,
                             values=(summary if exists else "❌ 파일이 없어요", Path(f["path"]).name, f["path"],
                                     "", "", ""), tags=("file", tag))
            for t in f.get("tasks", []):
                st = TASK_ICON.get(t.get("status"), "")
                if t.get("status") == "rendering" and t.get("job") in prog:
                    d, e = prog[t["job"]]
                    st = f"▶ 렌더 중 {d}/{e or '?'}"
                out = t.get("output") or ("(씬 설정 경로)" if (f["scan"].get("outputs") and len(f["tasks"]) == 1)
                                          else qc.auto_output(f["path"], t.get("camera")))
                tags = ("off",) if not t.get("enabled") else ("run",) if t.get("status") == "rendering" else \
                    ("bad",) if t.get("status") in ("failed", "skipped") else ()
                self.tree.insert(f["id"], "end", iid=t["id"], text="  ☑" if t.get("enabled") else "  ☐",
                                 values=(st if t.get("enabled") else "제외", "", "",
                                         qc.frames_label(t.get("frames"), f.get("scan")), out, t.get("camera") or "(현재 뷰)"),
                                 tags=tags)
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel[0])
        self.update_state()
        self.show_detail()

    def update_state(self):
        q = self.q
        tasks = [t for _f, t in qc.ordered_tasks(q) if t.get("enabled")]
        left = sum(t.get("status") == "waiting" for t in tasks)
        done = sum(t.get("status") == "done" for t in tasks)
        if q.get("running") and q.get("paused"):
            s, color = f"⏸ 일시정지 · 남은 {left}건", WARN
        elif q.get("running") and not qc.in_window(q.get("schedule")):
            s, color = f"🕖 예약 대기 ({q['schedule'].get('start')} 시작) · {left}건", YELLOW
        elif q.get("running"):
            s, color = f"● 진행 중 · 완료 {done} / {len(tasks)}건", LIME
        else:
            s, color = f"대기열 {len(tasks)}건 · '설정 완료'를 누르면 시작해요", DIM
        self.state_var.set(s)
        self.state_lbl.configure(fg=color)
        self.go_btn.configure(text="대기열 다시 시작" if q.get("paused") else "설정 완료 · 대기열 시작")
        self.go_btn.state(["disabled"] if q.get("running") and not q.get("paused") else ["!disabled"])
        self.pause_btn.state(["!disabled"] if q.get("running") and not q.get("paused") else ["disabled"])

    def show_detail(self):
        sel = self.tree.selection()
        if not sel:
            self.detail.set("")
            return
        f, t = self.lookup(sel[0])
        if t is not None:
            self.detail.set(t.get("message") or (f"카메라 {t.get('camera') or '(현재 뷰)'} · "
                                                 + ("체크를 켜야 렌더해요" if not t.get("enabled") else "렌더 대상")))
            return
        if f is None:
            return
        sc = f.get("scan") or {}
        if sc.get("status") == "done":
            info = (f"{sc.get('width')}×{sc.get('height')} · {sc.get('renderer', '').replace('_', ' ')} · "
                    f"카메라 {len(sc.get('cameras', []))}개")
            _s, warns = qc.check_summary(sc)
            self.detail.set(info + ("  |  " + "  ·  ".join(warns) if warns else "  |  사전 점검 문제 없음"))
        else:
            self.detail.set(qc.check_summary(sc)[0] or "점검 대기 중 (에이전트가 백그라운드로 씬을 열어 확인해요)")

    def lookup(self, iid):
        for f in self.q["files"]:
            if f["id"] == iid:
                return f, None
            for t in f.get("tasks", []):
                if t["id"] == iid:
                    return f, t
        return None, None

    # ------------------------------------------------------------ 편집
    def edit(self, fn):
        try:
            self.store.edit(fn)
        except TimeoutError as e:
            messagebox.showwarning("렌더 대기열", str(e))
        self.refresh(force=True)

    def add(self):
        paths = filedialog.askopenfilenames(title="렌더할 3ds Max 파일", filetypes=[("3ds Max 씬", "*.max")])
        if paths:
            self.edit(lambda q: qc.add_files(q, [os.path.normpath(p) for p in paths]))

    def remove(self):
        sel = self.tree.selection()
        if not sel:
            return
        f, t = self.lookup(sel[0])
        if t is not None and t.get("status") == "rendering" or t is None and f and any(
                x.get("status") == "rendering" for x in f.get("tasks", [])):
            messagebox.showinfo("렌더 대기열", "렌더 중인 항목은 지울 수 없어요. 웹이나 트레이에서 먼저 중지해 주세요.")
            return

        def fn(q):
            for ff in q["files"]:
                if t is None and ff["id"] == f["id"]:
                    q["files"].remove(ff)
                    return q
                if t is not None:
                    ff["tasks"] = [x for x in ff.get("tasks", []) if x["id"] != t["id"]]
            return q
        self.edit(fn)

    def move(self, d):
        sel = self.tree.selection()
        if not sel:
            return
        f, t = self.lookup(sel[0])
        if t is None:
            self.edit(lambda q: qc.move_file(q, f["id"], d) or q)
            return

        def fn(q):  # 같은 파일 안에서 카메라 순서 바꾸기
            for ff in q["files"]:
                ids = [x["id"] for x in ff.get("tasks", [])]
                if t["id"] in ids:
                    i = ids.index(t["id"])
                    j = max(0, min(len(ids) - 1, i + d))
                    ff["tasks"].insert(j, ff["tasks"].pop(i))
            return q
        self.edit(fn)

    def rescan(self):
        sel = self.tree.selection()
        f = self.lookup(sel[0])[0] if sel else None
        targets = [f["id"]] if f else [x["id"] for x in self.q["files"]]

        def fn(q):
            for ff in q["files"]:
                if ff["id"] in targets and ff["scan"].get("status") != "scanning":
                    ff["scan"] = {"status": "pending"}
            return q
        self.edit(fn)

    def clear_done(self):
        def fn(q):
            for ff in q["files"]:
                for t in ff.get("tasks", []):
                    if t.get("status") in ("done", "failed", "skipped", "stopped"):
                        t.update(status="waiting", enabled=False, message="")
            q["files"] = [ff for ff in q["files"] if any(t.get("enabled") for t in ff.get("tasks", []))
                          or ff["scan"].get("status") != "done"]
            return q
        if messagebox.askyesno("렌더 대기열", "끝난 항목을 정리할까요?\n(체크가 모두 꺼진 파일은 목록에서 빠져요)"):
            self.edit(fn)

    def set_task(self, tid, **kw):
        def fn(q):
            _f, t = qc.find_task(q, tid)
            if t is not None:
                t.update(kw)
            return q
        self.edit(fn)

    def on_click(self, e):
        if self.tree.identify_column(e.x) != "#0" or self.tree.identify_element(e.x, e.y) == "Treeitem.indicator":
            return
        iid = self.tree.identify_row(e.y)
        f, t = self.lookup(iid)
        if t is not None and t.get("status") != "rendering":
            self.set_task(t["id"], enabled=not t.get("enabled"))
            return "break"

    def on_menu(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        f, t = self.lookup(iid)
        m = tk.Menu(self.root, tearoff=0, bg=SURF2, fg=TEXT, activebackground="#3D4520", font=FONT)
        if t is not None:
            m.add_command(label="다시 렌더하도록 대기로", command=lambda: self.set_task(t["id"], status="waiting",
                                                                                 retried=False, message=""))
            m.add_command(label="이 카메라 작업 복제 (다른 프레임용)", command=lambda: self.duplicate(t["id"]))
        m.add_command(label="다시 점검", command=self.rescan)
        m.add_command(label="삭제", command=self.remove)
        m.tk_popup(e.x_root, e.y_root)

    def duplicate(self, tid):
        def fn(q):
            for ff in q["files"]:
                for i, t in enumerate(ff.get("tasks", [])):
                    if t["id"] == tid:
                        ff["tasks"].insert(i + 1, dict(t, id=qc.new_id("t"), status="waiting", message="", job=None))
                        return q
            return q
        self.edit(fn)

    def on_double(self, e):
        iid, col = self.tree.identify_row(e.y), self.tree.identify_column(e.x)
        if not iid or col == "#0":
            return "break"
        name = COLS[int(col[1:]) - 1]
        f, t = self.lookup(iid)
        if t is None:
            if name == "path":  # 파일 경로 바꾸기 → 다시 점검
                p = filedialog.askopenfilename(title="3ds Max 파일", initialdir=str(Path(f["path"]).parent),
                                               filetypes=[("3ds Max 씬", "*.max")])
                if p:
                    def fn(q):
                        for ff in q["files"]:
                            if ff["id"] == f["id"]:
                                ff.update(path=os.path.normpath(p), scan={"status": "pending"}, tasks=[])
                        return q
                    self.edit(fn)
            return "break"
        if t.get("status") == "rendering" or name not in ("frames", "output", "camera"):
            return "break"
        if name == "output" and (e.state & 0x0001):  # Shift+더블클릭: 폴더 고르기
            d = filedialog.askdirectory(title="저장 폴더")
            if d:
                base = Path(qc.auto_output(f["path"], t.get("camera"))).name
                self.set_task(t["id"], output=os.path.normpath(os.path.join(d, base)))
            return "break"
        x, y, w, h = self.tree.bbox(iid, col)
        cur = {"frames": t.get("frames") or "", "output": t.get("output") or "", "camera": t.get("camera") or ""}[name]
        var = tk.StringVar(value=cur)
        if name == "camera":
            w_ = ttk.Combobox(self.tree, textvariable=var, values=(f.get("scan") or {}).get("cameras", []),
                              state="readonly")
            w_.bind("<<ComboboxSelected>>", lambda ev: done())
        else:
            w_ = ttk.Entry(self.tree, textvariable=var)
        w_.place(x=x, y=y, width=max(w, 180), height=h)
        w_.focus_set()
        if name != "camera":
            w_.select_range(0, "end")
        self.editor = w_
        if name == "frames":
            self.detail.set("프레임: 비우면 씬 설정대로 · 예) 0-240   0-240/2 (2프레임마다)   1,5,10-20")
        elif name == "output":
            self.detail.set("저장경로: 비우면 자동(프로젝트\\render\\파일이름_카메라\\) · 파일 이름 끝은 _.exr 처럼 · "
                            "Shift+더블클릭으로 폴더 고르기")

        def done(_e=None, save=True):
            if self.editor is None:
                return
            val = var.get().strip()
            self.editor = None
            w_.destroy()
            if save and val != cur:
                if name == "frames" and val and not qc.parse_frames(val, None):
                    messagebox.showwarning("렌더 대기열", f"프레임 형식을 알 수 없어요: {val}")
                elif name == "output" and val and not os.path.splitext(val)[1]:
                    val = os.path.join(val, Path(qc.auto_output(f["path"], t.get("camera"))).name)
                    self.set_task(t["id"], output=val)
                else:
                    self.set_task(t["id"], **{name: val})
                    return
            self.refresh(force=True)
        w_.bind("<Return>", done)
        w_.bind("<Escape>", lambda ev: done(save=False))
        w_.bind("<FocusOut>", done)
        return "break"

    # ------------------------------------------------------------ 옵션 · 시작
    def save_opts(self):
        def fn(q):
            q["defaults"].update(exists=self.exists.get(), on_fail=self.on_fail.get())
            q["schedule"] = {"mode": self.sched.get(), "start": self.s_start.get().strip() or "19:00",
                             "end": self.s_end.get().strip() or "09:00"}
            return q
        self.edit(fn)

    def go(self):
        self.save_opts()
        q = self.store.load()
        tasks = [(f, t) for f, t in qc.ordered_tasks(q) if t.get("enabled")]
        if not tasks:
            messagebox.showinfo("렌더 대기열", "렌더할 카메라가 없어요. 파일을 추가하고 카메라에 체크해 주세요.")
            return
        pending = [Path(f["path"]).name for f, _t in tasks if f["scan"].get("status") in ("pending", "scanning")]
        bad = [Path(f["path"]).name for f, _t in tasks if f["scan"].get("status") == "failed"
               or f["scan"].get("missing")]
        msg = f"{len(tasks)}건을 대기열 순서대로 렌더할까요?"
        if pending:
            msg += f"\n\n아직 점검 중인 파일은 점검이 끝나면 이어서 렌더해요: {', '.join(sorted(set(pending)))}"
        if bad:
            msg += f"\n\n⚠️ 점검에서 문제가 나온 파일: {', '.join(sorted(set(bad)))}"
        if not messagebox.askyesno("렌더 대기열", msg):
            return

        def fn(q):
            for _f, t in qc.ordered_tasks(q):
                if t.get("enabled") and t.get("status") in ("failed", "skipped", "stopped"):
                    t.update(status="waiting", retried=False)
            q.update(running=True, paused=False, started=time.time())
            return q
        self.edit(fn)

    def pause(self):
        self.edit(lambda q: q.update(paused=True) or q)
        messagebox.showinfo("렌더 대기열", "지금 렌더 중인 항목은 끝까지 하고, 다음 항목부터 멈춰요.")


def main():
    root = tk.Tk()
    QueueApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
