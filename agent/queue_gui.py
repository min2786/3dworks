# -*- coding: utf-8 -*-
"""SID 렌더링 대기열 창 (tkinter). 트레이 앱과 별도 프로세스(--queue)로 실행된다.

queue.json 을 고치면 에이전트가 2초 안에 읽어 불러오기(사전 점검)·렌더를 진행한다.
표는 Canvas 로 직접 그린다: 칸 경계선, 그룹(파일) 경계선, 윈도우식 다중 선택(Ctrl·Shift), 다중 편집.
"""
import json
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import agent
import queue_core as qc
from settings_gui import BG, DIM, ERR, FONT, FONT_B, FONT_H, LIME, SURF, SURF2, TEXT, WARN, YELLOW, asset

TITLE = "SID 렌더링 대기열"
# (키, 제목, 기본 너비, 늘어나는 비율)
COLS = [("check", "우선순위", 74, 0), ("status", "상태", 190, 0), ("name", "파일이름", 160, 0),
        ("path", "파일경로", 160, 2), ("frames", "프레임", 132, 0), ("output", "저장경로", 200, 3),
        ("camera", "카메라이름", 150, 0)]
TASK_STATUS = {"waiting": "대기", "rendering": "렌더 중", "done": "완료", "failed": "실패",
               "skipped": "건너뜀", "stopped": "중지됨"}

ROW_FILE, ROW_TASK, HEAD_H = 30, 26, 30
C_FILE_BG, C_TASK_BG, C_SEL, C_SEL_FILE = "#2D2D2D", "#232323", "#36401C", "#3E4A1E"
C_GRID, C_GROUP, C_HEAD = "#343434", "#5C5C5C", "#2A2A2A"
C_OFF = "#6B6B6B"


STATUS_DOT = {"waiting": "#8A8A8A", "rendering": LIME, "done": LIME, "failed": ERR, "skipped": WARN,
              "stopped": "#8A8A8A"}
LOG_COLOR = {"info": TEXT, "ok": LIME, "warn": WARN, "error": ERR}


def strip_icon(text):
    """상태 문구 앞의 이모지(✅ ⚠️ ❌)는 점 아이콘으로 대신 그린다."""
    for ic in ("✅ ", "⚠️ ", "❌ ", "⚠ "):
        if text.startswith(ic):
            return text[len(ic):]
    return text


def round_rect(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


class Table(tk.Frame):
    """칸 경계선이 있는 트리형 표. rows: [{iid, kind, cells, colors, off}]"""

    def __init__(self, master, app):
        super().__init__(master, bg=C_GROUP)
        self.app = app
        self.font = tkfont.Font(family=FONT[0], size=FONT[1])
        self.font_b = tkfont.Font(family=FONT_B[0], size=FONT_B[1], weight="bold")
        self.head = tk.Canvas(self, height=HEAD_H, bg=C_HEAD, highlightthickness=0, bd=0)
        self.body = tk.Canvas(self, bg=C_TASK_BG, highlightthickness=0, bd=0, takefocus=1)
        self.ys = ttk.Scrollbar(self, orient="vertical", command=self.body.yview)
        self.body.configure(yscrollcommand=self.ys.set)
        self.head.grid(row=0, column=0, sticky="ew", padx=(1, 0), pady=(1, 0))
        self.body.grid(row=1, column=0, sticky="nsew", padx=(1, 0), pady=(0, 1))
        self.ys.grid(row=0, column=1, rowspan=2, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.rows, self.tops, self.widths, self.xs = [], [], [], []
        self.sel, self.anchor = set(), None
        self.body.bind("<Configure>", lambda e: self.layout())
        self.body.bind("<Button-1>", self.on_click)
        self.body.bind("<Double-1>", self.on_double)
        self.body.bind("<Button-3>", self.on_menu)
        self.body.bind("<MouseWheel>", lambda e: self.body.yview_scroll(int(-e.delta / 120), "units"))
        self.body.bind("<Button-4>", lambda e: self.body.yview_scroll(-1, "units"))
        self.body.bind("<Button-5>", lambda e: self.body.yview_scroll(1, "units"))
        self.body.bind("<Control-a>", lambda e: self.select_all())
        self.body.bind("<Delete>", lambda e: app.remove())

    # ---------------------------------------------------- 배치
    def layout(self):
        w = max(600, self.body.winfo_width())
        fixed = sum(c[2] for c in COLS)
        extra = max(0, w - fixed)
        grow = sum(c[3] for c in COLS) or 1
        self.widths = [c[2] + (extra * c[3] // grow) for c in COLS]
        self.widths[-1] += max(0, w - sum(self.widths))  # 반올림 오차는 마지막 칸에 → 오른쪽 끝이 항상 맞음
        self.xs = [0]
        for cw in self.widths:
            self.xs.append(self.xs[-1] + cw)
        self.draw()

    def set_rows(self, rows):
        self.rows = rows
        ids = {r["iid"] for r in rows}
        self.sel &= ids
        if self.anchor not in ids:
            self.anchor = None
        self.draw()

    def fit(self, text, width, font):
        text = str(text or "")
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def draw(self):
        if not self.widths:
            return
        h, b = self.head, self.body
        h.delete("all")
        b.delete("all")
        for i, (key, title, *_r) in enumerate(COLS):
            h.create_text(self.xs[i] + 10, HEAD_H / 2, text=title, anchor="w", fill=DIM, font=self.font_b)
            if i:
                h.create_line(self.xs[i], 6, self.xs[i], HEAD_H - 6, fill=C_GROUP)
        h.create_line(0, HEAD_H - 1, self.xs[-1], HEAD_H - 1, fill=C_GROUP)
        y, self.tops = 0, []
        for n, r in enumerate(self.rows):
            rh = ROW_FILE if r["kind"] == "file" else ROW_TASK
            self.tops.append(y)
            sel = r["iid"] in self.sel
            bg = (C_SEL_FILE if r["kind"] == "file" else C_SEL) if sel else (
                C_FILE_BG if r["kind"] == "file" else C_TASK_BG)
            b.create_rectangle(0, y, self.xs[-1], y + rh, fill=bg, width=0)
            font = self.font_b if r["kind"] == "file" else self.font
            cy = y + rh / 2
            for i, (key, *_r) in enumerate(COLS):
                x0 = self.xs[i]
                if i:
                    b.create_line(x0, y, x0, y + rh, fill=C_GRID)
                if key == "check":
                    self.draw_check(r, x0, cy)
                    continue
                txt = r["cells"].get(key, "")
                pad = 10
                color = r.get("colors", {}).get(key) or (C_OFF if r.get("off") else TEXT)
                if key == "status" and r.get("dot"):
                    b.create_oval(x0 + 11, cy - 4, x0 + 19, cy + 4, fill=r["dot"], width=0)
                    if r.get("ring"):  # 렌더 중: 바깥 고리
                        b.create_oval(x0 + 8, cy - 7, x0 + 22, cy + 7, outline=r["dot"], width=1)
                    pad = 30
                    txt = strip_icon(txt)
                b.create_text(x0 + pad, cy, anchor="w", fill=color, font=font,
                              text=self.fit(txt, self.widths[i] - pad - 8, font))
            nxt = self.rows[n + 1] if n + 1 < len(self.rows) else None
            group_end = nxt is None or nxt["kind"] == "file"
            b.create_line(0, y + rh - 1, self.xs[-1], y + rh - 1, fill=C_GROUP if group_end else C_GRID)
            if group_end and nxt is not None:  # 파일과 파일 사이는 2px 진한 선
                b.create_line(0, y + rh, self.xs[-1], y + rh, fill=C_GROUP)
                y += 1
            y += rh
        if not self.rows:
            b.create_text(self.xs[-1] / 2, 60, text="3ds Max 파일(.max)을 여기에 끌어다 놓거나 '+ 파일 추가'를 누르세요",
                          fill=DIM, font=self.font)
        self.tops.append(y)
        b.configure(scrollregion=(0, 0, self.xs[-1], max(y, 1)))

    def draw_check(self, r, x0, cy):
        b = self.body
        if r["kind"] == "file":  # 펼침 표시 + 순번 배지
            b.create_polygon(x0 + 12, cy - 3, x0 + 20, cy - 3, x0 + 16, cy + 2, fill=DIM, width=0)
            round_rect(b, x0 + 28, cy - 10, x0 + 52, cy + 10, 6, fill="#3A3A3A")
            b.create_text(x0 + 40, cy, text=str(r["cells"].get("check", "")), fill=YELLOW, font=self.font_b)
            return
        x, s = x0 + 34, 16  # 둥근 체크박스
        if r.get("off"):
            round_rect(b, x, cy - s / 2, x + s, cy + s / 2, 5, fill="", outline="#5E5E5E", width=1.5)
        else:
            round_rect(b, x, cy - s / 2, x + s, cy + s / 2, 5, fill=LIME, outline=LIME)
            b.create_line(x + 4, cy, x + 7, cy + 3.5, x + 12.5, cy - 3.5, fill="#1B1B1B", width=2,
                          capstyle="round", joinstyle="round")

    # ---------------------------------------------------- 위치 → 행·열
    def hit(self, e):
        y = self.body.canvasy(e.y)
        x = self.body.canvasx(e.x)
        row = None
        for n in range(len(self.rows)):
            if self.tops[n] <= y < self.tops[n + 1]:
                row = n
                break
        col = None
        for i in range(len(COLS)):
            if self.xs[i] <= x < self.xs[i + 1]:
                col = COLS[i][0]
        return row, col

    def bbox(self, n, key):
        i = [c[0] for c in COLS].index(key)
        y0 = self.tops[n] - self.body.canvasy(0)
        rh = ROW_FILE if self.rows[n]["kind"] == "file" else ROW_TASK
        return self.xs[i], y0, self.widths[i], rh

    # ---------------------------------------------------- 선택 (윈도우 방식)
    def select_all(self):
        self.sel = {r["iid"] for r in self.rows}
        self.draw()
        self.app.show_detail()
        return "break"

    def on_click(self, e):
        self.body.focus_set()
        n, col = self.hit(e)
        if n is None:
            self.sel, self.anchor = set(), None
            self.draw()
            self.app.show_detail()
            return
        iid = self.rows[n]["iid"]
        ctrl, shift = bool(e.state & 0x0004), bool(e.state & 0x0001)
        if col == "check" and self.rows[n]["kind"] == "task" and not ctrl and not shift:
            self.app.toggle(iid)  # 체크 칸 클릭 = 렌더 포함/제외
            return
        if shift and self.anchor is not None:
            ids = [r["iid"] for r in self.rows]
            a, b = sorted((ids.index(self.anchor), n))
            rng = set(ids[a:b + 1])
            self.sel = (self.sel | rng) if ctrl else rng
        elif ctrl:
            self.sel ^= {iid}
            self.anchor = iid
        else:
            self.sel, self.anchor = {iid}, iid
        self.draw()
        self.app.show_detail()

    def on_double(self, e):
        n, col = self.hit(e)
        if n is None:
            return
        iid = self.rows[n]["iid"]
        if iid not in self.sel:
            self.sel, self.anchor = {iid}, iid
            self.draw()
        self.app.on_double(n, iid, col)

    def on_menu(self, e):
        n, _col = self.hit(e)
        if n is None:
            return
        iid = self.rows[n]["iid"]
        if iid not in self.sel:
            self.sel, self.anchor = {iid}, iid
            self.draw()
        self.app.on_menu(e)


class QueueApp:
    def __init__(self, root):
        self.root = root
        self.store = qc.QueueStore(agent.APP_DIR)
        self.q = self.store.load()
        self.version = None
        self.editor = None
        root.title(TITLE)
        root.configure(bg=BG)
        root.geometry("1280x780")
        root.minsize(980, 500)
        try:
            root.iconbitmap(str(asset("sid.ico")))
        except Exception:
            pass
        self.style()
        self.build()
        self.hook_drop()
        self.refresh(force=True)
        self.root.after(1500, self.poll)

    def style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=TEXT, font=FONT, fieldbackground=SURF2)
        s.configure("H.TLabel", background=BG, foreground=TEXT, font=FONT_H)
        s.configure("Lime.TButton", background=LIME, foreground="#1B1B1B", font=FONT_B, borderwidth=0, padding=(18, 8))
        s.map("Lime.TButton", background=[("active", "#C5E04A"), ("disabled", "#5A6420")])
        s.configure("Ghost.TButton", background=SURF2, foreground=TEXT, borderwidth=0, padding=(12, 6))
        s.map("Ghost.TButton", background=[("active", "#3A3A3A")], foreground=[("disabled", "#666")])
        s.configure("TEntry", fieldbackground=SURF2, foreground=TEXT, padding=2)
        s.configure("Vertical.TScrollbar", background=SURF2, troughcolor=BG, bordercolor=BG, arrowcolor=DIM)

    # ------------------------------------------------------------ 화면
    def build(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 6))
        tk.Frame(top, bg=YELLOW, width=4, height=26).pack(side="left", padx=(0, 10))
        ttk.Label(top, text="렌더링 대기열", style="H.TLabel").pack(side="left")
        self.state_var = tk.StringVar()
        self.state_lbl = tk.Label(top, textvariable=self.state_var, bg=BG, fg=DIM, font=FONT)
        self.state_lbl.pack(side="left", padx=12)

        tools = tk.Frame(self.root, bg=BG)
        tools.pack(fill="x", padx=16, pady=(0, 8))
        for text, cmd in (("+ 파일 추가", self.add), ("제거", self.remove), ("▲", lambda: self.move(-1)),
                          ("▼", lambda: self.move(1)), ("불러오기", self.rescan), ("완료 항목 정리", self.clear_done)):
            ttk.Button(tools, text=text, style="Ghost.TButton", command=cmd).pack(side="left", padx=(0, 6))
        self.log_btn = tk.Button(tools, text="로그 보기", command=self.toggle_log, bg=SURF2, fg=TEXT, bd=0,
                                 activebackground="#3A3A3A", activeforeground=TEXT, font=FONT, padx=12, pady=4,
                                 relief="flat", highlightthickness=0, cursor="hand2")
        self.log_btn.pack(side="right")


        self.detail = tk.StringVar()
        detail = tk.Label(self.root, textvariable=self.detail, bg=BG, fg=DIM, font=FONT, anchor="w", justify="left",
                          wraplength=1200)

        opts = tk.Frame(self.root, bg=SURF, padx=14, pady=10)

        opts.columnconfigure(0, minsize=150)
        self.exists = tk.StringVar(value=self.q["defaults"].get("exists", "backup"))
        self.on_fail = tk.StringVar(value=self.q["defaults"].get("on_fail", "skip"))
        self.sched = tk.StringVar(value=self.q["schedule"].get("mode", "now"))
        self.s_start = tk.StringVar(value=self.q["schedule"].get("start", "19:00"))
        self.s_end = tk.StringVar(value=self.q["schedule"].get("end", "09:00"))
        r = 0
        for label, var, choices in (("기존 파일이 있으면", self.exists, qc.EXISTS), ("문제가 생기면", self.on_fail, qc.ON_FAIL)):
            tk.Label(opts, text=label, bg=SURF, fg=TEXT, font=FONT, anchor="w").grid(row=r, column=0, sticky="w")
            for k, (key, text) in enumerate(choices.items()):
                self.pill(opts, text, key, var).grid(row=r, column=1 + k, sticky="w", padx=(0, 8), pady=2)
            r += 1
        tk.Label(opts, text="렌더 시간", bg=SURF, fg=TEXT, font=FONT, anchor="w").grid(row=r, column=0, sticky="w")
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
        tk.Label(tf, text="  (예: 19:00 ~ 09:00 · 퇴근 후 밤사이)", bg=SURF, fg=DIM, font=FONT).pack(side="left")

        bottom = tk.Frame(self.root, bg=BG)
        # 창이 작아도 아래 옵션·버튼이 잘리지 않게 아래에서부터 쌓는다
        bottom.pack(side="bottom", fill="x", padx=16, pady=(0, 14))
        opts.pack(side="bottom", fill="x", padx=16, pady=(2, 8))
        detail.pack(side="bottom", fill="x", padx=18, pady=(6, 4))
        self.go_btn = ttk.Button(bottom, text="설정 완료 · 대기열 시작", style="Lime.TButton", command=self.go)
        self.go_btn.pack(side="right")
        self.pause_btn = ttk.Button(bottom, text="일시정지", style="Ghost.TButton", command=self.pause)
        self.pause_btn.pack(side="right", padx=8)
        tk.Label(bottom, text="렌더는 화면 없이 백그라운드(3dsmaxbatch)로, 항상 마지막으로 저장된 파일로 해요. "
                              "Max 작업은 계속하셔도 돼요.", bg=BG, fg=DIM, font=FONT).pack(side="left")

        self.pane = tk.PanedWindow(self.root, orient="vertical", bg=BG, sashwidth=6, bd=0, sashrelief="flat")
        self.pane.pack(fill="both", expand=True, padx=16)
        self.table = Table(self.pane, self)
        self.pane.add(self.table, stretch="always", minsize=160)
        self.build_log()

    # ------------------------------------------------------------ 로그 창
    def build_log(self):
        self.log_frame = tk.Frame(self.pane, bg=SURF)
        head = tk.Frame(self.log_frame, bg=SURF, padx=10, pady=6)
        head.pack(fill="x")
        self.log_mode = tk.StringVar(value="queue")
        for text, val in (("대기열 기록", "queue"), ("3ds Max 로그 (선택 항목)", "max")):
            tk.Radiobutton(head, text=text, value=val, variable=self.log_mode, command=lambda: self.show_log(True),
                           indicatoron=False, bg=SURF2, fg=DIM, selectcolor="#3D4520", activebackground="#3A3A3A",
                           activeforeground=TEXT, font=FONT, bd=0, relief="flat", padx=12, pady=3,
                           highlightthickness=0, cursor="hand2", offrelief="flat").pack(side="left", padx=(0, 6))
        tk.Button(head, text="로그 폴더 열기", command=self.open_log_dir, bg=SURF2, fg=TEXT, bd=0, font=FONT,
                  activebackground="#3A3A3A", activeforeground=TEXT, padx=10, pady=3, relief="flat", highlightthickness=0,
                  cursor="hand2").pack(side="right")
        tk.Button(head, text="복사", command=self.copy_log, bg=SURF2, fg=TEXT, bd=0, font=FONT,
                  activebackground="#3A3A3A", activeforeground=TEXT, padx=10, pady=3, relief="flat", highlightthickness=0,
                  cursor="hand2").pack(side="right", padx=6)
        body = tk.Frame(self.log_frame, bg=SURF)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.log_text = tk.Text(body, bg="#191919", fg=TEXT, font=(FONT[0], 9), relief="flat", bd=0, highlightthickness=0, padx=10,
                                pady=8, wrap="word", insertbackground=TEXT, height=9)
        ys = ttk.Scrollbar(body, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=ys.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        for lv, c in LOG_COLOR.items():
            self.log_text.tag_configure(lv, foreground=c)
        self.log_text.tag_configure("time", foreground="#7A7A7A")
        self.log_visible, self.log_seen, self.log_sig = False, 0, None

    def toggle_log(self, show=None):
        show = (not self.log_visible) if show is None else show
        if show and not self.log_visible:
            self.pane.add(self.log_frame, stretch="never", minsize=120, height=220)
        elif not show and self.log_visible:
            self.pane.forget(self.log_frame)
        self.log_visible = show
        if show:
            self.log_seen = len(self.q.get("log", []))
        self.update_log_btn()
        self.show_log(True)

    def update_log_btn(self):
        logs = self.q.get("log", [])
        new_err = any(e["level"] == "error" for e in logs[self.log_seen:])
        if self.log_visible:
            self.log_btn.configure(text="로그 닫기", fg=TEXT)
        else:
            self.log_btn.configure(text="● 로그 보기 (새 오류)" if new_err else "로그 보기", fg=ERR if new_err else TEXT)

    def max_log_path(self):
        sel = self.selected()
        if len(sel) != 1 or not self.q.get("log_dir"):
            return None, "표에서 항목 하나를 선택하면 그 항목의 3ds Max(3dsmaxbatch) 로그를 보여줘요."
        f, t = sel[0]
        name = f"render_{t['id']}.log" if t is not None else f"scan_{f['id']}.log"
        p = Path(self.q["log_dir"]) / name
        if not p.exists():
            return None, ("아직 이 항목의 로그가 없어요 (렌더하거나 불러오면 생겨요).\n" + str(p))
        return p, None

    def read_tail(self, p, n=300):
        raw = p.read_bytes()[-200000:]
        enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw[1:2] == b"\x00" else "utf-8"
        try:
            text = raw.decode(enc, errors="replace")
        except Exception:
            text = raw.decode("cp949", errors="replace")
        return "\n".join(text.splitlines()[-n:])

    def show_log(self, force=False):
        if not self.log_visible:
            self.update_log_btn()
            return
        mode = self.log_mode.get()
        if mode == "queue":
            logs = self.q.get("log", [])
            sig = ("q", len(logs), logs[-1]["ts"] if logs else 0)
        else:
            p, msg = self.max_log_path()
            sig = ("m", str(p), p.stat().st_mtime if p else msg)
        if not force and sig == self.log_sig:
            return
        self.log_sig = sig
        tx = self.log_text
        at_end = tx.yview()[1] > 0.98
        tx.configure(state="normal")
        tx.delete("1.0", "end")
        if mode == "queue":
            if not logs:
                tx.insert("end", "아직 기록이 없어요. 불러오기·렌더 시작·완료·문제가 여기에 쌓여요.", "time")
            for e in logs:
                tx.insert("end", time.strftime("%m/%d %H:%M:%S  ", time.localtime(e["ts"])), "time")
                tx.insert("end", e["text"] + "\n", e.get("level", "info"))
            self.log_seen = len(logs)
        elif p is None:
            tx.insert("end", msg, "time")
        else:
            tx.insert("end", str(p) + "\n\n", "time")
            for ln in self.read_tail(p).splitlines():
                low = ln.lower()
                tag = "error" if ("error" in low or "exception" in low or "오류" in ln or "실패" in ln) else \
                    "warn" if "warning" in low else "info"
                tx.insert("end", ln + "\n", tag)
        tx.configure(state="disabled")
        if at_end or force:
            tx.see("end")
        self.update_log_btn()

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.log_text.get("1.0", "end"))

    def open_log_dir(self):
        d = self.q.get("log_dir")
        if d and os.path.isdir(d) and sys.platform == "win32":
            os.startfile(d)

    def pill(self, parent, text, value, var):
        return tk.Radiobutton(parent, text=text, value=value, variable=var, command=self.save_opts, indicatoron=False,
                              bg=SURF2, fg=DIM, selectcolor="#3D4520", activebackground="#3A3A3A",
                              activeforeground=TEXT, font=FONT, bd=0, relief="flat", padx=12, pady=4,
                              highlightthickness=0, cursor="hand2", offrelief="flat")

    # ------------------------------------------------------------ 끌어다 놓기
    def hook_drop(self):
        if sys.platform != "win32":
            return
        try:
            import windnd
            windnd.hook_dropfiles(self.root, func=lambda files: self.root.after(0, self.on_drop, list(files)),
                                  force_unicode=True)
        except Exception as e:  # 끌어다 놓기가 안 돼도 '파일 추가' 버튼은 쓸 수 있음
            print("drag&drop 사용 불가:", e)

    def on_drop(self, files):
        paths = []
        for f in files:
            f = f.decode("mbcs") if isinstance(f, bytes) else str(f)
            if os.path.isdir(f):
                paths += sorted(str(p) for p in Path(f).glob("*.max"))
            elif f.lower().endswith(".max"):
                paths.append(f)
        if not paths:
            messagebox.showinfo(TITLE, "3ds Max 파일(.max)만 추가할 수 있어요.")
            return
        self.edit(lambda q: qc.add_files(q, [os.path.normpath(p) for p in paths]))

    # ------------------------------------------------------------ 데이터 → 화면
    def poll(self):
        try:
            self.refresh()
            if self.log_visible and self.log_mode.get() == "max":
                self.show_log()  # 3ds Max 로그는 파일이 계속 늘어나므로 따로 갱신
        finally:
            self.root.after(1500, self.poll)

    def progress_of(self):
        try:
            s = json.loads((agent.DATA / "state.json").read_text(encoding="utf-8"))
            return {j["id"]: (j.get("done", 0), j.get("expected")) for j in s.get("jobs", {}).values()}
        except Exception:
            return {}

    def out_text(self, f, t):
        if t.get("output"):
            return t["output"]
        if f["scan"].get("outputs") and len(f.get("tasks", [])) == 1:
            return "(씬 설정 경로)"
        return "자동 · " + qc.auto_output(f["path"], t.get("camera"))

    def refresh(self, force=False):
        if self.editor is not None:
            return
        q = self.store.load()
        prog = self.progress_of()
        sig = (q.get("version"), json.dumps(prog))
        if not force and sig == self.version:
            return
        self.version, self.q = sig, q
        rows = []
        for n, f in enumerate(sorted(q["files"], key=lambda x: x.get("order", 0)), 1):
            summary, warns = qc.check_summary(f.get("scan"))
            exists = os.path.exists(f["path"])
            st = f["scan"].get("status")
            color = ERR if st == "failed" or not exists else WARN if warns else LIME if st == "done" else DIM
            cams = len((f["scan"] or {}).get("cameras") or [])
            rows.append({"iid": f["id"], "kind": "file", "colors": {"status": color}, "dot": color,
                         "ring": st == "scanning",
                         "cells": {"check": n, "status": summary if exists else "파일이 없어요",
                                   "name": Path(f["path"]).name, "path": f["path"],
                                   "camera": f"카메라 {cams}개" if cams else ""}})
            for t in f.get("tasks", []):
                on = t.get("enabled")
                st = TASK_STATUS.get(t.get("status"), "")
                if t.get("status") == "rendering" and t.get("job") in prog:
                    d, e = prog[t["job"]]
                    st = f"렌더 중 {d}/{e or '?'}"
                tcolor = {"rendering": LIME, "failed": ERR, "skipped": WARN}.get(t.get("status"))
                rows.append({"iid": t["id"], "kind": "task", "off": not on,
                             "colors": {"status": tcolor} if on and tcolor else {},
                             "dot": STATUS_DOT.get(t.get("status")) if on else None,
                             "ring": t.get("status") == "rendering",
                             "cells": {"check": "", "status": st if on else "제외",
                                       "frames": qc.frames_label(t.get("frames"), f.get("scan")),
                                       "output": self.out_text(f, t), "camera": t.get("camera") or "(현재 뷰)"}})
        self.table.set_rows(rows)
        self.update_state()
        self.show_detail()
        self.show_log()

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

    def lookup(self, iid):
        for f in self.q["files"]:
            if f["id"] == iid:
                return f, None
            for t in f.get("tasks", []):
                if t["id"] == iid:
                    return f, t
        return None, None

    def selected(self):
        """선택된 (파일, 작업) 목록 — 표 순서대로"""
        out = [self.lookup(r["iid"]) for r in self.table.rows if r["iid"] in self.table.sel]
        return [x for x in out if x[0] is not None]

    def selected_tasks(self):
        return [(f, t) for f, t in self.selected() if t is not None and t.get("status") != "rendering"]

    def show_detail(self):
        if getattr(self, "log_visible", False) and self.log_mode.get() == "max":
            self.root.after_idle(self.show_log)
        sel = self.selected()
        if not sel:
            self.detail.set(".max 파일을 표에 끌어다 놓아 추가 · Ctrl·Shift로 여러 줄 선택 후 프레임·저장경로·카메라 칸을 "
                            "더블클릭하면 한꺼번에 바뀌어요 · 저장 폴더가 없으면 렌더할 때 새로 만들어요")
            return
        if len(sel) > 1:
            n = sum(1 for _f, t in sel if t is not None)
            self.detail.set(f"{len(sel)}줄 선택됨 (카메라 작업 {n}개) · 프레임·저장경로·카메라 칸을 더블클릭하면 한꺼번에 바뀌어요")
            return
        f, t = sel[0]
        if t is not None:
            self.detail.set(t.get("message") or (f"카메라 {t.get('camera') or '(현재 뷰)'} · "
                                                 + ("체크를 켜야 렌더해요" if not t.get("enabled") else "렌더 대상")))
            return
        sc = f.get("scan") or {}
        if sc.get("status") == "done":
            info = (f"{sc.get('width')}×{sc.get('height')} · {sc.get('renderer', '').replace('_', ' ')} · "
                    f"카메라 {len(sc.get('cameras', []))}개")
            _s, warns = qc.check_summary(sc)
            self.detail.set(info + ("  |  " + "  ·  ".join(warns) if warns else "  |  로드 완료 · 문제 없음"))
        else:
            self.detail.set(qc.check_summary(sc)[0] or "로드 대기 중 (에이전트가 백그라운드로 씬을 열어 확인해요)")

    # ------------------------------------------------------------ 편집
    def edit(self, fn):
        try:
            self.store.edit(fn)
        except TimeoutError as e:
            messagebox.showwarning(TITLE, str(e))
        self.refresh(force=True)

    def update_tasks(self, ids, **kw):
        ids = set(ids)

        def fn(q):
            for _f, t in qc.ordered_tasks(q):
                if t["id"] in ids:
                    t.update(kw)
            return q
        self.edit(fn)

    def add(self):
        paths = filedialog.askopenfilenames(title="렌더할 3ds Max 파일", filetypes=[("3ds Max 씬", "*.max")])
        if paths:
            self.edit(lambda q: qc.add_files(q, [os.path.normpath(p) for p in paths]))

    def remove(self):
        sel = self.selected()
        if not sel:
            return
        busy = any((t or {}).get("status") == "rendering" or t is None and any(
            x.get("status") == "rendering" for x in f.get("tasks", [])) for f, t in sel)
        if busy:
            messagebox.showinfo(TITLE, "렌더 중인 항목은 지울 수 없어요. 웹이나 트레이에서 먼저 중지해 주세요.")
            return
        if len(sel) > 1 and not messagebox.askyesno(TITLE, f"선택한 {len(sel)}줄을 지울까요?"):
            return
        files = {f["id"] for f, t in sel if t is None}
        tasks = {t["id"] for _f, t in sel if t is not None}

        def fn(q):
            q["files"] = [ff for ff in q["files"] if ff["id"] not in files]
            for ff in q["files"]:
                ff["tasks"] = [x for x in ff.get("tasks", []) if x["id"] not in tasks]
            return q
        self.edit(fn)

    def move(self, d):
        sel = self.selected()
        if not sel:
            return
        files = [f["id"] for f, t in sel if t is None]
        tasks = [t["id"] for _f, t in sel if t is not None]

        def fn(q):
            for fid in (files if d < 0 else list(reversed(files))):
                qc.move_file(q, fid, d)
            for ff in q["files"]:  # 같은 파일 안에서 카메라 순서 바꾸기
                for tid in (tasks if d < 0 else list(reversed(tasks))):
                    ids = [x["id"] for x in ff.get("tasks", [])]
                    if tid in ids:
                        i = ids.index(tid)
                        j = max(0, min(len(ids) - 1, i + d))
                        ff["tasks"].insert(j, ff["tasks"].pop(i))
            return q
        self.edit(fn)

    def rescan(self):
        sel = self.selected()
        targets = {f["id"] for f, _t in sel} or {x["id"] for x in self.q["files"]}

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
        if messagebox.askyesno(TITLE, "끝난 항목을 정리할까요?\n(체크가 모두 꺼진 파일은 목록에서 빠져요)"):
            self.edit(fn)

    def toggle(self, iid):
        f, t = self.lookup(iid)
        if t is None or t.get("status") == "rendering":
            return
        # 여러 줄이 선택된 상태에서 그중 하나의 체크를 누르면 선택된 작업 모두 같은 값으로
        ids = [x["id"] for _f, x in self.selected_tasks()] if iid in self.table.sel else [iid]
        self.update_tasks(ids or [iid], enabled=not t.get("enabled"))

    def on_menu(self, e):
        sel = self.selected()
        tasks = self.selected_tasks()
        m = tk.Menu(self.root, tearoff=0, bg=SURF2, fg=TEXT, activebackground="#3D4520", font=FONT)
        if tasks:
            ids = [t["id"] for _f, t in tasks]
            m.add_command(label="렌더에 포함 (체크)", command=lambda: self.update_tasks(ids, enabled=True))
            m.add_command(label="렌더에서 제외", command=lambda: self.update_tasks(ids, enabled=False))
            m.add_command(label="다시 렌더하도록 대기로", command=lambda: self.update_tasks(
                ids, status="waiting", retried=False, message=""))
            m.add_command(label="프레임을 씬 설정대로", command=lambda: self.update_tasks(ids, frames=""))
            m.add_command(label="저장경로를 자동으로", command=lambda: self.update_tasks(ids, output=""))
            if len(tasks) == 1:
                m.add_command(label="이 카메라 작업 복제 (다른 프레임용)", command=lambda: self.duplicate(ids[0]))
            m.add_separator()
        if sel:
            m.add_command(label="불러오기 (다시 로드)", command=self.rescan)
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

    def on_double(self, n, iid, col):
        f, t = self.lookup(iid)
        if f is None:
            return
        if t is None:
            if col == "path" and len(self.table.sel) == 1:  # 파일 바꾸기 → 다시 불러오기
                p = filedialog.askopenfilename(title="3ds Max 파일", initialdir=str(Path(f["path"]).parent),
                                               filetypes=[("3ds Max 씬", "*.max")])
                if p:
                    def fn(q):
                        for ff in q["files"]:
                            if ff["id"] == f["id"]:
                                ff.update(path=os.path.normpath(p), scan={"status": "pending"}, tasks=[])
                        return q
                    self.edit(fn)
            return
        tasks = self.selected_tasks()
        if not tasks:
            if t.get("status") == "rendering":
                messagebox.showinfo(TITLE, "렌더 중인 작업은 고칠 수 없어요.")
            return
        ids = [x["id"] for _f, x in tasks]
        if col == "output":
            start = Path(t["output"]).parent if t.get("output") else \
                Path(qc.auto_output(f["path"], t.get("camera"))).parent.parent
            d = filedialog.askdirectory(title=f"저장 폴더 선택 ({len(ids)}개 작업에 적용)", initialdir=str(start))
            if d:
                def fn(q):  # 폴더만 고르면 파일 이름은 '파일이름_카메라_.exr' 로 자동
                    for ff, tt in qc.ordered_tasks(q):
                        if tt["id"] in ids:
                            tt["output"] = os.path.normpath(os.path.join(
                                d, Path(qc.auto_output(ff["path"], tt.get("camera"))).name))
                    return q
                self.edit(fn)
            return
        if col == "camera":
            cams = (f.get("scan") or {}).get("cameras") or []
            if not cams:
                return
            m = tk.Menu(self.root, tearoff=0, bg=SURF2, fg=TEXT, activebackground="#3D4520", font=FONT)
            for c in cams:
                m.add_command(label=("✓ " if c == t.get("camera") else "   ") + c,
                              command=lambda c=c: self.set_camera(ids, c))
            x, y, _w, h = self.table.bbox(n, "camera")
            m.tk_popup(self.table.body.winfo_rootx() + x, self.table.body.winfo_rooty() + int(y + h))
            return
        if col == "frames":
            self.edit_frames(n, t, ids)

    def set_camera(self, ids, cam):
        def fn(q):  # 그 파일에 있는 카메라일 때만 바꿈
            for ff, tt in qc.ordered_tasks(q):
                if tt["id"] in ids and cam in ((ff.get("scan") or {}).get("cameras") or []):
                    tt["camera"] = cam
            return q
        self.edit(fn)

    def edit_frames(self, n, t, ids):
        x, y, w, h = self.table.bbox(n, "frames")
        var = tk.StringVar(value=t.get("frames") or "")
        ent = tk.Entry(self.table.body, textvariable=var, bg=SURF2, fg=TEXT, insertbackground=TEXT, font=FONT,
                       relief="flat", highlightthickness=1, highlightcolor=LIME, highlightbackground=LIME)
        ent.place(x=x + 1, y=y + 1, width=max(w, 160) - 2, height=h - 2)
        ent.focus_set()
        ent.select_range(0, "end")
        self.editor = ent
        self.detail.set(f"프레임 ({len(ids)}개 작업에 적용) · 비우면 씬 설정대로 · 예) 0-240   0-240/2 (2프레임마다)   1,5,10-20")

        def done(_e=None, save=True):
            if self.editor is None:
                return
            val = var.get().strip()
            self.editor = None
            ent.destroy()
            if save:
                if val and not qc.parse_frames(val, None):
                    messagebox.showwarning(TITLE, f"프레임 형식을 알 수 없어요: {val}")
                else:
                    self.update_tasks(ids, frames=val)
                    return
            self.refresh(force=True)
        ent.bind("<Return>", done)
        ent.bind("<Escape>", lambda ev: done(save=False))
        ent.bind("<FocusOut>", done)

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
            messagebox.showinfo(TITLE, "렌더할 카메라가 없어요. 파일을 추가하고 카메라에 체크해 주세요.")
            return
        pending = [Path(f["path"]).name for f, _t in tasks if f["scan"].get("status") in ("pending", "scanning")]
        bad = [Path(f["path"]).name for f, _t in tasks if f["scan"].get("status") == "failed"
               or f["scan"].get("missing")]
        msg = f"{len(tasks)}건을 대기열 순서대로 렌더할까요?"
        if pending:
            msg += f"\n\n아직 로드 중인 파일은 로드가 끝나면 이어서 렌더해요: {', '.join(sorted(set(pending)))}"
        if bad:
            msg += f"\n\n⚠️ 로드에서 문제가 나온 파일: {', '.join(sorted(set(bad)))}"
        if not messagebox.askyesno(TITLE, msg):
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
        messagebox.showinfo(TITLE, "지금 렌더 중인 항목은 끝까지 하고, 다음 항목부터 멈춰요.")


def main():
    root = tk.Tk()
    QueueApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
