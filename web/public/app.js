// 3dworks · SID 렌더링 모니터 대시보드 (빌드 도구 없이 쓰는 순수 JS)
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const main = $("#main");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const APP = { max: "3ds Max", ae: "After Effects" };
const RESULT = {
  ok: ["정상 완료", "ok"], partial: ["중단됨", "warn"], stopped: ["사용자 중지", "warn"],
  error: ["오류로 중단", "error"], crash: ["강제 종료", "error"], unknown: ["확인 불가", ""],
};
const STATE_NAME = { D: "완료", R: "렌더링 중", Q: "남음", X: "문제", N: "렌더링 안 됨" };

let skew = 0; // 서버 시각 - 브라우저 시각
const now = () => Date.now() / 1000 + skew;
const pad = (n) => String(n).padStart(2, "0");
function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h}시간 ${m}분`;
  if (m) return `${m}분 ${s}초`;
  return `${s}초`;
}
function ago(ts) {
  if (!ts) return "기록 없음";
  const d = now() - ts;
  if (d < 60) return "방금";
  if (d < 3600) return `${Math.floor(d / 60)}분 전`;
  if (d < 86400) return `${Math.floor(d / 3600)}시간 전`;
  return `${Math.floor(d / 86400)}일 전`;
}
function clock(ts) { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; }
function stamp(ts) { const d = new Date(ts * 1000); return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${clock(ts)}`; }
const base = (p) => String(p || "").split(/[\\/]/).pop();
const dir = (p) => String(p || "").replace(/[\\/][^\\/]*$/, "");

// ------------------------------------------------------------------ 에이전트 최신 버전 (GitHub 릴리스)
let LATEST = null;
const vt = (v) => (String(v || "").match(/\d+/g) || []).slice(0, 3).map(Number);
function isNewer(a, b) { const x = vt(a), y = vt(b); for (let i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; }
fetch("https://api.github.com/repos/min2786/3dworks/releases?per_page=20")
  .then((r) => r.json())
  .then((list) => {
    for (const r of Array.isArray(list) ? list : []) {
      if (r.draft || r.prerelease || !String(r.tag_name).startsWith("agent-v")) continue;
      const v = r.tag_name.slice(7);
      if (!LATEST || isNewer(v, LATEST.v)) LATEST = { v, url: r.html_url };
    }
  }).catch(() => {});
function versionChip(info) {
  if (!info || !info.agent) return "";
  const old = LATEST && isNewer(LATEST.v, info.agent);
  return old ? `<a class="chip warn cut" href="${esc(LATEST.url)}" target="_blank" rel="noopener" title="PC 앱이 자동으로 업데이트돼요 (설정에 따라)">v${esc(info.agent)} → v${esc(LATEST.v)} 업데이트 가능</a>`
    : `<span class="chip cut">v${esc(info.agent)}</span>`;
}

// ------------------------------------------------------------------ API
async function api(path, opts = {}) {
  const r = await fetch(path, {
    credentials: "same-origin", ...opts,
    headers: { "content-type": "application/json", ...(opts.headers || {}) },
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body,
  });
  if (r.status === 401) { showLogin(); throw new Error("login"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `오류 ${r.status}`);
  if (data.now) skew = data.now - Date.now() / 1000;
  return data;
}

// ------------------------------------------------------------------ 공통 조각
function jobRemaining(j) {
  if (j.status !== "active" || !j.eta) return null;
  return Math.max(0, j.eta - (now() - (j.updated || now())));
}
function pct(j) { return j.expected ? Math.min(100, Math.floor((j.done || 0) * 100 / j.expected)) : null; }
function sceneName(j) {
  const n = base(j.scene) || (j.app === "ae" ? "(저장 안 된 프로젝트)" : "(저장 안 된 씬)");
  const comps = (j.items || []).map((i) => i.name);
  if (j.camera) return `${n} · 📷 ${j.camera}`;
  return comps.length ? `${n} · ${comps[0]}${comps.length > 1 ? ` 외 ${comps.length - 1}` : ""}` : n;
}

// ------------------------------------------------------------------ 렌더링 대기열
const Q_STATUS = { waiting: ["대기", ""], rendering: ["렌더링 중", "run"], done: ["완료", "ok"], failed: ["실패", "error"],
  skipped: ["건너뜀", "warn"], stopped: ["중지됨", ""] };
function queueTasks(q) {
  return (q && q.files || []).flatMap((f) => f.tasks.filter((t) => t.enabled).map((t) => ({ f, t })));
}
function queueState(q) {
  const tasks = queueTasks(q);
  const left = tasks.filter((x) => x.t.status === "waiting" || x.t.status === "rendering").length;
  const done = tasks.filter((x) => x.t.status === "done").length;
  if (!q || !q.running) return { text: tasks.length ? `대기열 ${tasks.length}건 · 시작 전` : "", cls: "", left, done, total: tasks.length };
  if (q.paused) return { text: `일시정지 · 남은 ${left}건`, cls: "warn", left, done, total: tasks.length };
  if (!q.in_window) return { text: `예약 대기 · ${(q.schedule || {}).start || ""} 시작`, cls: "", left, done, total: tasks.length };
  return { text: `진행 중 · ${done}/${tasks.length}건 완료`, cls: "ok", left, done, total: tasks.length };
}
function queueSection(pc) {
  const q = pc.queue;
  if (!q || !(q.files || []).length) return "";
  const st = queueState(q);
  const ctl = !pc.online ? "" : q.running && !q.paused
    ? `<button class="btn ghost small" data-cmd="queue_pause" data-pc="${esc(pc.id)}">⏸ 대기열 일시정지</button>`
    : st.left ? `<button class="btn small" data-cmd="queue_resume" data-pc="${esc(pc.id)}">▶ ${q.paused ? "대기열 다시 시작" : "대기열 시작"}</button>` : "";
  const mv = (f, d, label) => pc.online
    ? `<button class="btn ghost small icon" title="${d < 0 ? "위로" : "아래로"}" data-cmd="queue_move" data-pc="${esc(pc.id)}" data-args='${JSON.stringify({ file: f.id, dir: d })}'>${label}</button>` : "";
  const files = q.files.map((f, i) => {
    const tasks = f.tasks.filter((t) => t.enabled);
    const bad = f.scan === "failed" ? "error" : f.warnings && f.warnings.length ? "warn" : "";
    return `<div class="qfile">
      <div class="qhead"><span class="qnum num">${i + 1}</span>
        <div class="qname"><b>${esc(f.name)}</b><div class="dim qpath">${esc(f.path)}</div></div>
        <span class="qmove">${i > 0 ? mv(f, -1, "▲") : ""}${i < q.files.length - 1 ? mv(f, 1, "▼") : ""}</span></div>
      ${f.check ? `<div class="qcheck ${bad}">${esc(f.check)}${f.warnings && f.warnings.length > 1 ? ` 외 ${f.warnings.length - 1}건` : ""}</div>` : ""}
      ${tasks.length ? `<div class="qtasks">${tasks.map((t) => {
        const [lbl, cls] = Q_STATUS[t.status] || [t.status, ""];
        const link = t.job && t.status !== "waiting" ? `href="#/job/${esc(pc.id)}.${esc(t.job)}"` : "";
        return `<a class="qtask" ${link}><span class="chip ${cls} cut">${lbl}</span>
          <span class="qcam">📷 ${esc(t.camera || "현재 뷰")}</span><span class="dim num">${esc(t.frames)}</span>
          ${t.eta ? `<span class="dim">약 ${fmtDur(t.eta)}</span>` : ""}
          ${t.message ? `<span class="qmsg dim">${esc(t.message)}</span>` : ""}</a>`;
      }).join("")}</div>` : `<div class="dim qempty">렌더링할 카메라가 체크되지 않았어요</div>`}
    </div>`;
  }).join("");
  return `<div class="section-title"><h2>렌더링 대기열</h2>
      <span style="display:flex;gap:8px;align-items:center">${st.text ? `<span class="chip ${st.cls} cut">${esc(st.text)}</span>` : ""}${ctl}</span></div>
    <div class="card cut qcard">${files}
      <div class="dim qnote">항목 추가·카메라·프레임 편집은 PC의 트레이 아이콘 → '렌더링 대기열…'에서 해요.</div></div>`;
}
function statusChip(j, pcOnline = true) {
  if (j.status === "active" && !pcOnline) return `<span class="chip error cut">PC 연결 끊김</span>`;
  if (j.status === "active") {
    if (j.paused) return `<span class="chip warn cut">⏸ 일시정지됨</span>`;
    if (j.warned) return `<span class="chip warn cut">멈춤 의심</span>`;
    return `<span class="chip run cut"><i class="dot run"></i>렌더링 중</span>`;
  }
  const [t, c] = RESULT[j.result] || ["종료", ""];
  return `<span class="chip ${c} cut">${t}</span>`;
}
function progressText(j) {
  const p = pct(j), rem = jobRemaining(j);
  const parts = [];
  if (j.expected === 1) parts.push("단일 이미지");
  else if (j.expected) parts.push(`<span class="num">${j.done || 0}/${j.expected}</span> 프레임 · <span class="num">${p}%</span>`);
  else parts.push(`<span class="num">${j.done || 0}</span> 프레임`);
  if (j.status === "active") {
    parts.push(`경과 ${fmtDur(now() - j.started)}`);
    if (rem != null && j.expected > 1 && !j.warned) parts.push(`남은 약 ${fmtDur(rem)} · <span class="num">${clock(now() + rem)}</span> 완료 예정`);
  } else if (j.ended) {
    parts.push(`소요 ${fmtDur(j.ended - j.started)}`);
    parts.push(`${stamp(j.ended)} 종료`);
  }
  return parts.join(" · ");
}
function barClass(j) {
  if (j.status === "active") return j.warned ? "warn" : "";
  return j.result === "ok" ? "" : j.result === "error" || j.result === "crash" ? "error" : "warn";
}
function warnText(w) {
  return w === "idle" ? "CPU 사용이 멈춘 상태예요. 오류 창이 떠 있는지 확인해 주세요."
    : "새 프레임이 한동안 나오지 않고 있어요.";
}
const shotLabel = () => "렌더링 창";
// 화면은 렌더링 중일 때만 렌더링 창(프레임 버퍼 + 진행 창)을 보여준다. 대기 중이거나 예전 전체 화면 캡처는 숨김
function liveShot(pc, job) {  // job: 지금 렌더링 중인 작업 (없으면 대기 중)
  return !!(pc.shot_ts && job && pc.online && (pc.info || {}).shot_kind === "render" && pc.shot_ts >= (job.started || 0) - 5);
}
function shotEmpty(pc, rendering) {
  if (!pc.online) return "오프라인";
  if (!rendering) return "대기 중 · 렌더링이 시작되면 렌더링 창과 진행 창을 보여줘요";
  return "렌더링 창을 찾는 중… (백그라운드 대기열 렌더링은 화면이 없어요)";
}
function remoteBtn(pc, small = true) {
  return pc.remote_url
    ? `<a class="btn ghost ${small ? "small" : ""}" href="${esc(pc.remote_url)}" target="_blank" rel="noopener">SID Remote ↗</a>`
    : "";
}
function timeline(events, pcs) {
  if (!events.length) return `<div class="empty-note">아직 기록이 없어요.</div>`;
  const pcName = (id) => (pcs || []).find((p) => p.id === id)?.name;
  return `<ul class="timeline">${events.map((e) => {
    const lines = String(e.body || "").split("\n").filter(Boolean);
    const title = esc(e.title || "").replace(/ · [^·]*$/, "");
    const t = e.job_id ? `<a class="title" href="#/job/${esc(e.job_id)}">${title}</a>` : `<span class="title">${title}</span>`;
    return `<li><i class="lv ${esc(e.level)}"></i><span class="when num">${stamp(e.ts)}</span>
      <div>${pcs && pcName(e.pc_id) ? `<span class="dim">${esc(pcName(e.pc_id))} · </span>` : ""}${t}
      ${lines.length ? `<div class="body">${esc(lines.join("\n"))}</div>` : ""}</div></li>`;
  }).join("")}</ul>`;
}
function lightbox(src, cap) {
  const lb = $("#lightbox");
  $("img", lb).src = src;
  $(".lb-cap", lb).textContent = cap || "";
  lb.hidden = false;
}
$("#lightbox").addEventListener("click", () => { $("#lightbox").hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { $("#lightbox").hidden = true; closeModal(); } });
document.addEventListener("click", (e) => {
  const z = e.target.closest("[data-zoom]");
  if (z) { e.preventDefault(); lightbox(z.dataset.zoom, z.dataset.cap); }
});

// ------------------------------------------------------------------ 페이지 나누기 (8개씩)
const PAGE = {};
function pager(key, d) {
  const pages = Math.max(1, Math.ceil((d.total || 0) / (d.per || 8)));
  if (pages <= 1) return "";
  const p = d.page || 0;
  return `<div class="pager">
    <button class="btn ghost small" data-page-key="${key}" data-page="${p - 1}" ${p <= 0 ? "disabled" : ""}>‹ 이전</button>
    <span class="num dim">${p + 1} / ${pages}</span>
    <button class="btn ghost small" data-page-key="${key}" data-page="${p + 1}" ${p >= pages - 1 ? "disabled" : ""}>다음 ›</button></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-page-key]");
  if (!b || b.disabled) return;
  PAGE[b.dataset.pageKey] = Math.max(0, Number(b.dataset.page));
  tick();
});

// ------------------------------------------------------------------ 원격 제어 버튼
const CONFIRM = {
  stop: "렌더링을 종료할까요?\n지금까지 저장된 프레임은 그대로 남아요.",
  start: "지금 3ds Max에 열려 있는 씬을 현재 렌더링 설정으로 렌더링할까요?\nPC에서 작업 중이면 렌더링하는 동안 Max를 쓸 수 없어요.",
  continue: "이어서 렌더링할까요?\n같은 씬이 Max에 열려 있어야 하고, 이미 저장된 프레임은 건너뛰어요.",
  rerender: "After Effects 백그라운드 렌더링을 다시 시작할까요?",
};
function cmdBtn(action, label, pcId, jobId, cls = "ghost") {
  return `<button class="btn ${cls}" data-cmd="${action}" data-pc="${esc(pcId)}" data-job="${esc(jobId || "")}">${label}</button>`;
}
function jobControls(j, pc) {
  if (!pc || !pc.online) return "";
  if (j.status === "active") {
    return (j.paused ? cmdBtn("resume", "▶ 재개", pc.id, j.id, "") : cmdBtn("pause", "⏸ 일시정지", pc.id, j.id))
      + cmdBtn("stop", "⏹ 렌더링 종료", pc.id, j.id, "danger");
  }
  if (j.result !== "ok" && j.app === "max") return cmdBtn("continue", "↻ 이어서 렌더링", pc.id, j.id, "");
  if (j.app === "ae") return cmdBtn("rerender", "↻ 다시 렌더링", pc.id, j.id);
  return "";
}
function cmdStatus(cmds, jobId) {
  const c = (cmds || []).find((x) => !jobId || !x.job_id || x.job_id === jobId);
  if (!c || now() - (c.done_at || c.created) > 300) return "";
  const map = { pending: ["⏳", "PC에 전달하는 중…", ""], sent: ["⏳", "PC가 처리하는 중…", ""],
    done: ["✅", c.result || "완료", "ok"], failed: ["❌", c.result || "실패", "error"],
    expired: ["⌛", "PC가 응답하지 않아 취소됐어요", "error"] };
  if (c.status === "needs_choice") {
    let info = {};
    try { info = JSON.parse(c.result || "{}"); } catch {}
    const a = (pol) => `data-cmd="start" data-pc="${esc(c.pc_id || "")}" data-args='${JSON.stringify({ exists: pol })}'`;
    return `<div class="choice cut">
      <div><b>⚠️ 출력 폴더에 기존 렌더링 파일이 ${info.count || ""}개 있어요.</b>
        <div class="dim" style="font-size:12px;word-break:break-all">${esc(info.dir || "")}</div>
        <div class="dim" style="font-size:12px">어떻게 할까요?</div></div>
      <div class="controls">
        <button class="btn" ${a("backup")}>백업 후 새로 렌더링</button>
        <button class="btn ghost" ${a("skip")}>기존 프레임 건너뛰기</button>
        <button class="btn ghost" ${a("overwrite")}>덮어쓰기</button>
        <button class="btn ghost" data-cancel-cmd="${c.id}">취소</button>
      </div></div>`;
  }
  if (c.status === "cancelled") return "";
  const [icon, text, cls] = map[c.status] || ["", c.status, ""];
  return `<div class="cmdline ${cls} cut">${icon} 원격 ${esc(c.label)} · ${esc(text)}</div>`;
}
document.addEventListener("click", async (e) => {
  const cc = e.target.closest("[data-cancel-cmd]");
  if (cc) { await api(`/api/commands/${cc.dataset.cancelCmd}/cancel`, { method: "POST" }); tick(); return; }
  const b = e.target.closest("[data-cmd]");
  if (!b) return;
  const action = b.dataset.cmd;
  const args = b.dataset.args ? JSON.parse(b.dataset.args) : null;
  if (!args && CONFIRM[action] && !confirm(CONFIRM[action])) return;
  if (args && args.exists === "overwrite" && !confirm("기존 렌더링 파일을 덮어쓸까요? 되돌릴 수 없어요.")) return;
  b.disabled = true;
  try {
    await api(`/api/pcs/${b.dataset.pc}/commands`, { method: "POST", body: { action, job_id: b.dataset.job || null, args } });
    tick();
  } catch (err) {
    if (err.message !== "login") alert(err.message);
    b.disabled = false;
  }
});

// ------------------------------------------------------------------ 로그인
function showLogin() {
  stopTimer();
  $("#logout").hidden = true;
  main.innerHTML = `<form class="login cut" id="loginForm">
    <div class="logo"><img src="/sid_mark.png" alt=""><img src="/sid_wordmark_white.png" alt="SID"></div>
    <div class="field"><label for="pw">관리자 비밀번호</label><input id="pw" type="password" autocomplete="current-password" autofocus></div>
    <div class="err" id="loginErr"></div>
    <button class="btn" style="width:100%;justify-content:center">로그인</button></form>`;
  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/login", { method: "POST", body: { password: $("#pw").value } });
      route();
    } catch (err) { if (err.message !== "login") $("#loginErr").textContent = err.message; else $("#loginErr").textContent = "비밀번호가 맞지 않아요"; }
  });
}
$("#logout").addEventListener("click", async () => { await fetch("/api/logout"); showLogin(); });

// ------------------------------------------------------------------ 라우터 + 자동 갱신
let timer = null, view = null, viewKey = "";
function stopTimer() { clearTimeout(timer); timer = null; }
async function tick() {
  stopTimer();
  try {
    await view();
    $("#synced").textContent = `${clock(now())} 갱신`;
    $("#logout").hidden = false;
  } catch (e) {
    if (e.message === "login") return;
    console.error(e);
    $("#synced").textContent = `연결 오류: ${e.message}`;
  }
  timer = setTimeout(tick, document.hidden ? 30000 : 5000);
}
function route() {
  for (const k in PAGE) delete PAGE[k];
  const h = location.hash || "#/";
  let m;
  if ((m = h.match(/^#\/pc\/(\w+)/))) { viewKey = h; view = (() => { let first = true; return async () => { await pcView(m[1], first); first = false; }; })(); }
  else if ((m = h.match(/^#\/job\/([\w.\-]+)/))) { viewKey = h; view = () => jobView(m[1]); }
  else { viewKey = "#/"; view = overview; }
  main.innerHTML = `<div class="loading">불러오는 중…</div>`;
  window.scrollTo(0, 0);
  tick();
}
window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => { if (!document.hidden && view) tick(); });

// ------------------------------------------------------------------ 전체 현황
async function overview() {
  const [d, ev] = await Promise.all([api("/api/overview"), api(`/api/events?page=${PAGE.ov_ev || 0}`)]);
  const online = d.pcs.filter((p) => p.online).length;
  const running = d.pcs.reduce((n, p) => n + p.active.length, 0);
  const probs = d.pcs.reduce((n, p) => n + p.problems24h, 0);
  main.innerHTML = `
    <div class="summary">
      <div class="stat cut"><div class="label">PC</div><div class="value">${d.pcs.length}<span class="dim" style="font-size:16px"> · 온라인 ${online}</span></div></div>
      <div class="stat cut"><div class="label">렌더링 중</div><div class="value" style="color:var(--sid-yellow)">${running}</div></div>
      <div class="stat cut ${probs ? "hot" : ""}"><div class="label">최근 24시간 문제</div><div class="value">${probs}</div></div>
    </div>
    <div class="pcs">${d.pcs.map(pcCard).join("")}
      <div class="pc add cut" id="addPc"><span class="plus">+</span><b>PC 추가</b><span class="faint" style="font-size:13px">렌더링·작업 PC를 연결해요</span></div>
    </div>
    <div class="section-title"><h2>최근 기록</h2></div>
    <div class="card cut">${timeline(ev.events, d.pcs)}${pager("ov_ev", ev)}</div>`;
  $("#addPc").addEventListener("click", openAddPc);
}

function pcCard(pc) {
  const info = pc.info || {};
  const j = pc.active[0];
  const shot = liveShot(pc, j)
    ? `<div class="shot" data-zoom="/img/shot:${pc.id}?t=${pc.shot_ts}" data-cap="${esc(pc.name)} · ${stamp(pc.shot_ts)}"><img src="/img/shot:${pc.id}?t=${pc.shot_ts}" alt="" loading="lazy">`
    : `<div class="shot"><div class="empty">${shotEmpty(pc, !!j)}</div>`;
  let body;
  if (j) {
    body = `<a href="#/job/${esc(j.id)}" style="display:flex;flex-direction:column;gap:8px">
      <div class="jobline"><span class="chip cut">${APP[j.app] || j.app}</span><span class="scene">${esc(sceneName(j))}</span></div>
      <div class="bar ${barClass(j)}"><i style="width:${pct(j) ?? 0}%"></i></div>
      <div class="meta">${progressText(j)}</div></a>
      ${!pc.online ? `<div class="alert error cut">🚨 렌더링 중에 PC 신호가 끊겼어요 (${ago(pc.last_seen)})</div>` : j.warned ? `<div class="alert cut">⚠️ ${warnText(j.warned)}</div>` : ""}
      ${pc.active.length > 1 ? `<div class="meta">외 ${pc.active.length - 1}건 렌더링 중</div>` : ""}`;
  } else if (pc.last) {
    const l = pc.last;
    body = `<div class="meta">대기 중</div>
      <a href="#/job/${esc(l.id)}" class="jobline">${statusChip(l)}<span class="scene">${esc(sceneName(l))}</span><span class="dim" style="white-space:nowrap">${ago(l.ended)}</span></a>`;
  } else {
    body = `<div class="meta">아직 렌더링 기록이 없어요.</div>`;
  }
  const cpu = info.cpu != null ? `CPU <span class="num">${Math.round(info.cpu)}%</span>` : "";
  const ram = info.ram ? ` · RAM <span class="num">${info.ram.used}/${info.ram.total}GB</span>` : "";
  return `<div class="pc cut">
    ${shot}
      <span class="badge"><i class="dot ${pc.online ? (j ? "run" : "on") : ""}"></i>${pc.online ? (j ? "렌더링 중" : "온라인") : `오프라인 · ${ago(pc.last_seen)}`}</span>
      ${liveShot(pc, j) ? `<span class="age">${shotLabel(info)} ${ago(pc.shot_ts)}</span>` : ""}
    </div>
    <div class="pc-body">
      <div class="pc-name"><b>${esc(pc.name)}</b><span style="display:flex;gap:6px">${queueState(pc.queue).left ? `<a class="chip cut" href="#/pc/${pc.id}">대기열 ${queueState(pc.queue).left}건</a>` : ""}${pc.problems24h ? `<span class="chip warn cut">문제 ${pc.problems24h}</span>` : ""}${LATEST && info.agent && isNewer(LATEST.v, info.agent) ? versionChip(info) : ""}</span></div>
      ${body}
    </div>
    <div class="pc-foot"><span class="dim">${cpu}${ram}</span>
      <span class="acts">${remoteBtn(pc)}<a class="btn ghost small" href="#/pc/${pc.id}">자세히</a></span></div>
  </div>`;
}

// ------------------------------------------------------------------ PC 추가 (연결 코드)
function closeModal() { const m = $("#modal"); m.hidden = true; m.innerHTML = ""; }
function openAddPc() {
  const m = $("#modal");
  m.innerHTML = `<form class="box cut" id="pairForm">
    <h2>PC 추가</h2>
    <div class="field"><label>PC 이름</label><input id="pcName" placeholder="예: 작업1 (렌더링)" autofocus></div>
    <div class="err" id="pairErr"></div>
    <div class="actions"><button type="button" class="btn ghost" data-close>취소</button><button class="btn">연결 코드 만들기</button></div>
  </form>`;
  m.hidden = false;
  m.onclick = (e) => { if (e.target === m || e.target.closest("[data-close]")) closeModal(); };
  $("#pairForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/pcs/pair", { method: "POST", body: { name: $("#pcName").value } });
      m.innerHTML = `<div class="box cut"><h2>연결 코드</h2>
        <div class="code">${r.code}</div>
        <div class="dim" style="text-align:center;font-size:13px">10분 동안 유효 (<span id="cd"></span>)</div>
        <ol class="steps">
          <li>연결할 PC에 SID Render Monitor 에이전트를 설치해요.</li>
          <li><code>config.toml</code>의 <code>[cloud]</code> 항목에 <code>url = "${esc(location.origin)}"</code> 를 넣어요.</li>
          <li>에이전트 폴더에서 <code>start_agent.bat --pair ${r.code}</code> 를 실행해요.</li>
        </ol>
        <div class="actions"><button class="btn" data-close>확인</button></div></div>`;
      const cd = () => { const s = Math.max(0, r.expires - now()); const el = $("#cd"); if (el) { el.textContent = `${Math.floor(s / 60)}:${pad(Math.floor(s % 60))}`; if (s > 0) setTimeout(cd, 1000); } };
      cd();
    } catch (err) { if (err.message !== "login") $("#pairErr").textContent = err.message; }
  });
}

// ------------------------------------------------------------------ PC 상세
async function pcView(id, first) {
  const [d, pj, pe] = await Promise.all([api(`/api/pcs/${id}`), api(`/api/pcs/${id}/jobs?page=${PAGE.pc_jobs || 0}`),
    api(`/api/events?pc=${id}&page=${PAGE.pc_ev || 0}`)]);
  const pc = d.pc, info = pc.info || {};
  if (first) {
    main.innerHTML = `
      <div class="crumb"><a href="#/">전체 현황</a> › PC</div>
      <div class="headline"><div><h1 id="pcTitle"></h1><div class="chips" id="pcChips"></div></div>
        <div id="pcRemote"></div></div>
      <div class="cols"><div id="pcShot"></div><div class="card cut" id="pcSys"></div></div>
      <div id="pcActive"></div>
      <div id="pcQueue"></div>
      <div class="section-title"><h2>렌더링 기록</h2></div><div class="card cut" id="pcJobs"></div>
      <div class="section-title"><h2>이벤트 타임라인</h2></div><div class="card cut" id="pcEvents"></div>
      <div class="section-title"><h2>설정</h2></div>
      <form class="card cut" id="pcForm">
        <div class="cols even" style="margin:0">
          <div class="field"><label>PC 이름</label><input name="name" value="${esc(pc.name)}"></div>
          <div class="field"><label>SID Remote 접속 주소</label><input name="remote_url" placeholder="https://…" value="${esc(pc.remote_url || "")}"></div>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
          <button type="button" class="btn danger small" id="pcDel">PC 삭제</button>
          <span><span class="dim" id="pcSaved" style="font-size:13px;margin-right:8px"></span><button class="btn">저장</button></span>
        </div>
      </form>`;
    $("#pcForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      await api(`/api/pcs/${id}`, { method: "PATCH", body: { name: f.get("name"), remote_url: f.get("remote_url") } });
      $("#pcSaved").textContent = "저장했어요";
      tick();
    });
    $("#pcDel").addEventListener("click", async () => {
      if (!confirm(`'${pc.name}' PC와 모든 렌더링 기록을 삭제할까요? 되돌릴 수 없어요.`)) return;
      await api(`/api/pcs/${id}`, { method: "DELETE" });
      location.hash = "#/";
    });
  }
  $("#pcTitle").textContent = pc.name;
  $("#pcChips").innerHTML = `<span class="chip ${pc.online ? "ok" : ""} cut"><i class="dot ${pc.online ? "on" : ""}"></i>${pc.online ? "온라인" : "오프라인"}</span>
    <span class="chip cut">마지막 신호 ${ago(pc.last_seen)}</span>${info.hostname ? `<span class="chip cut">${esc(info.hostname)}</span>` : ""}`;
  const idle = !d.jobs.some((j) => j.status === "active");
  const canStart = pc.online && idle && (info.apps || {}).max;
  $("#pcRemote").innerHTML = `<div class="controls">${canStart ? cmdBtn("start", "▶ 열린 씬 렌더링 시작", pc.id, "", "") : ""}${remoteBtn(pc, false)}</div>`
    + (pc.remote_url ? "" : `<div class="dim" style="font-size:12px;margin-top:6px;text-align:right">SID Remote 주소를 설정에서 입력하면 바로가기가 생겨요</div>`)
    + cmdStatus(d.commands);
  const activeJob = d.jobs.find((j) => j.status === "active");
  const rendering = !!activeJob;
  $("#pcShot").innerHTML = liveShot(pc, activeJob)
    ? `<div class="shot cut" data-zoom="/img/shot:${pc.id}?t=${pc.shot_ts}" data-cap="${esc(pc.name)} · ${stamp(pc.shot_ts)}"><img src="/img/shot:${pc.id}?t=${pc.shot_ts}" alt=""><span class="age">${shotLabel(info)} ${stamp(pc.shot_ts)} · ${ago(pc.shot_ts)}</span></div>`
    : `<div class="shot cut"><div class="empty">${shotEmpty(pc, rendering)}</div></div>`;
  $("#pcSys").innerHTML = sysCard(info);
  $("#pcActive").innerHTML = d.jobs.filter((j) => j.status === "active").map((j) => `
    <div class="section-title"><h2>지금 렌더링 중</h2><a class="btn small" href="#/job/${esc(j.id)}">렌더링 상세 →</a></div>
    <a class="card cut" href="#/job/${esc(j.id)}" style="display:flex;flex-direction:column;gap:10px">
      <div class="jobline">${statusChip(j)}<span class="chip cut">${APP[j.app] || j.app}</span><span class="scene">${esc(sceneName(j))}</span></div>
      <div class="bar big ${barClass(j)}"><i style="width:${pct(j) ?? 0}%"></i></div>
      <div class="meta">${progressText(j)}</div>
      ${j.warned ? `<div class="alert cut">⚠️ ${warnText(j.warned)}</div>` : ""}</a>`).join("");
  $("#pcQueue").innerHTML = queueSection(pc);
  $("#pcJobs").innerHTML = jobsTable(pj.jobs) + pager("pc_jobs", pj);
  $("#pcEvents").innerHTML = timeline(pe.events) + pager("pc_ev", pe);
}

function sysCard(info) {
  const meter = (label, v, txt) => `<div class="meter"><span class="dim">${label}</span><div class="bar ${v > 90 ? "error" : v > 75 ? "warn" : ""}"><i style="width:${Math.min(100, v || 0)}%"></i></div><span class="num">${txt}</span></div>`;
  let h = `<h3>시스템</h3>`;
  if (info.cpu != null) h += meter("CPU", info.cpu, `${Math.round(info.cpu)}%`);
  if (info.ram) h += meter("RAM", info.ram.used * 100 / info.ram.total, `${info.ram.used}/${info.ram.total}GB`);
  for (const g of info.gpus || []) h += meter("GPU", g.util, `${g.util}% · ${g.temp}°C`);
  for (const dk of info.disks || []) h += meter(esc(dk.drive), 100 - dk.free * 100 / dk.total, `${Math.round(dk.free)}GB 남음`);
  const apps = info.apps || {};
  h += `<dl class="kv" style="margin-top:14px">
    <dt>3ds Max</dt><dd>${apps.max ? `<span class="chip ok cut">실행 중</span>` : `<span class="chip cut">꺼짐</span>`}</dd>
    <dt>After Effects</dt><dd>${apps.ae ? `<span class="chip ok cut">실행 중</span>` : `<span class="chip cut">꺼짐</span>`}</dd>
    ${info.agent ? `<dt>PC 앱 버전</dt><dd>${versionChip(info)}</dd>` : ""}</dl>`;
  return h;
}

function jobsTable(jobs) {
  if (!jobs.length) return `<div class="empty-note">렌더링 기록이 없어요.</div>`;
  return `<table class="list"><thead><tr><th>시작</th><th>프로그램</th><th>씬</th><th>프레임</th><th>소요</th><th>결과</th></tr></thead><tbody>
    ${jobs.map((j) => `<tr class="link" onclick="location.hash='#/job/${esc(j.id)}'">
      <td class="num">${stamp(j.started)}</td><td>${APP[j.app] || esc(j.app)}</td><td>${esc(sceneName(j))}</td>
      <td class="num">${j.expected === 1 ? "1장" : `${j.done || 0}/${j.expected ?? "?"}`}</td>
      <td>${fmtDur((j.ended || now()) - j.started)}</td><td>${statusChip(j)}</td></tr>`).join("")}</tbody></table>`;
}

// ------------------------------------------------------------------ 렌더링 상세 / 리포트
function frameNumbers(j) {
  const f = j.frames;
  if (Array.isArray(f)) return f;
  if (f && f.start != null) {
    const out = [], nth = Math.max(1, f.nth || 1);
    for (let x = f.start; x <= f.end && out.length < 20000; x += nth) out.push(x);
    return out;
  }
  return Array.from({ length: j.expected || (j.states || "").length || 0 }, (_, i) => i + 1);
}
function frameSpecText(j) {
  const f = j.frames;
  if (j.expected === 1) return "단일 이미지";
  if (f && f.start != null) return `${f.start}~${f.end}${f.nth > 1 ? ` · ${f.nth}프레임마다` : ""} → ${j.expected}장`;
  if (Array.isArray(f)) return `지정 프레임 ${f.length}장`;
  return j.expected ? `${j.expected}프레임` : "";
}

async function jobView(id) {
  const d = await api(`/api/jobs/${encodeURIComponent(id)}`);
  const j = d.job, pc = d.pc || {};
  const nums = frameNumbers(j);
  let states = (j.states || "").padEnd(nums.length, j.status === "active" ? "Q" : "N").slice(0, nums.length);
  if (j.status !== "active") states = states.replace(/[QR]/g, "N");
  const thumbTs = new Map(d.thumbs);  // 프레임 → 이미지 갱신 시각 (캐시 무효화용)
  const thumbs = { has: (n) => thumbTs.has(n) };
  const doneIdx = [...states].map((s, i) => (s === "D" ? i : -1)).filter((i) => i >= 0);
  const curIdx = states.indexOf("R");
  const p = pct(j), rem = jobRemaining(j);
  const secs = j.frame_secs || [];
  const timg = (n) => `/img/thumb:${j.id}:${n}?t=${thumbTs.get(n) || 0}`;
  const lastSrc = d.last_ts ? `/img/last:${j.id}?t=${d.last_ts}` : null;
  const lastDone = thumbTs.size ? Math.max(...thumbTs.keys()) : (doneIdx.length ? nums[doneIdx[doneIdx.length - 1]] : null);
  const active = j.status === "active";
  const [rt, rc] = RESULT[j.result] || ["종료", ""];

  // 지금 / 결과 패널
  let nowPanel;
  const lost = active && pc.online === false;
  if (lost) {
    nowPanel = `<div class="label">상태</div><div class="big bad">연결 끊김</div>
      <div class="dim" style="font-size:13px">PC 마지막 신호 ${ago(pc.last_seen)}</div>
      <div class="alert error cut" style="margin-top:14px">PC가 꺼졌거나 먹통일 수 있어요. 프레임 ${curIdx >= 0 ? nums[curIdx] : ""} 렌더링 중에 신호가 끊겼어요.</div>`;
  } else if (active) {
    const st = j.stage && j.stage.ts && now() - j.stage.ts < 600 ? j.stage : null;
    nowPanel = `<div class="label">지금 렌더링 중인 프레임</div>
      <div class="big">${j.expected === 1 ? "STILL" : curIdx >= 0 ? nums[curIdx] : "—"}</div>
      <div class="dim" style="font-size:13px">${j.expected > 1 ? `${(j.done || 0) + 1}번째 / 총 ${j.expected}장` : "단일 이미지 렌더링"}</div>
      ${st ? `<div class="stage"><div style="display:flex;justify-content:space-between"><span>${esc(st.text || "")}</span><span class="num">${st.pct != null ? Math.round(st.pct) + "%" : ""}</span></div>
        <div class="bar"><i style="width:${st.pct || 0}%"></i></div></div>` : ""}
      ${j.paused ? `<div class="alert cut" style="margin-top:14px">⏸ 원격으로 일시정지된 상태예요. [재개]를 누르면 이어서 렌더링해요.</div>`
        : j.warned ? `<div class="alert cut" style="margin-top:14px">⚠️ ${warnText(j.warned)}</div>` : ""}`;
  } else {
    nowPanel = `<div class="label">렌더링 결과</div>
      <div class="big ${j.result === "ok" ? "done" : "bad"}">${rt}</div>
      <div class="dim" style="font-size:13px">${j.ended ? `${stamp(j.ended)} 종료` : ""}</div>
      ${j.result !== "ok" ? `<div class="alert ${rc === "error" ? "error" : ""} cut" style="margin-top:14px">${esc(problemReason(d.events) || "자세한 내용은 아래 타임라인을 확인하세요.")}</div>` : ""}`;
  }

  const lastPanel = lastSrc
    ? `<div class="last-img cut" data-zoom="${lastSrc}" data-cap="최근 완료 프레임 ${lastDone ?? ""}"><img src="${lastSrc}" alt=""><span class="cap">최근 완료 ${lastDone != null && j.expected > 1 ? `· 프레임 <span class="num">${lastDone}</span>` : ""}</span></div>`
    : `<div class="last-img cut"><div class="shot"><div class="empty">완료된 프레임 이미지가 아직 없어요</div></div></div>`;

  const avg = j.avg || (secs.length ? secs.reduce((a, b) => a + b, 0) / secs.length : 0);
  const stats = `<div class="bigpct">${p ?? "—"}<span class="dim" style="font-size:20px">%</span></div>
    <dl class="kv" style="margin-top:14px">
      <dt>완료</dt><dd class="num">${j.done || 0} / ${j.expected ?? "?"}</dd>
      <dt>${active ? "경과" : "소요"}</dt><dd>${fmtDur((j.ended || now()) - j.started)}</dd>
      ${active && rem != null && j.expected > 1 && !j.warned ? `<dt>남은 시간</dt><dd>약 ${fmtDur(rem)}</dd><dt>완료 예정</dt><dd class="num">${clock(now() + rem)}</dd>` : ""}
      ${avg ? `<dt>프레임당 평균</dt><dd>${fmtDur(avg)}</dd>` : ""}
      <dt>시작</dt><dd class="num">${stamp(j.started)}</dd>
    </dl>`;

  const recent = doneIdx.slice(-12).reverse().filter((i) => thumbs.has(nums[i]));
  const strip = recent.length ? `<div class="section-title"><h2>최근 완료 프레임</h2></div>
    <div class="strip">${recent.map((i) => `<figure data-zoom="${timg(nums[i])}" data-cap="프레임 ${nums[i]}"><img src="${timg(nums[i])}" alt="" loading="lazy"><figcaption>${nums[i]}</figcaption></figure>`).join("")}</div>` : "";

  const many = nums.length > 400;
  const cells = nums.map((n, i) => {
    const s = states[i];
    const zoom = (s === "D" || s === "X") && thumbs.has(n) ? ` data-zoom="${timg(n)}" data-cap="프레임 ${n}"` : "";
    const sec = secs[i] ? ` · ${fmtDur(secs[i])}` : "";
    return `<div class="f ${s}" title="프레임 ${n} · ${STATE_NAME[s] || ""}${sec}"${zoom}>${many ? "" : n}</div>`;
  }).join("");
  const count = (c) => [...states].filter((s) => s === c).length;

  main.innerHTML = `
    <div class="crumb no-print"><a href="#/">전체 현황</a> › <a href="#/pc/${esc(j.pc_id)}">${esc(pc.name || "PC")}</a> › 렌더링</div>
    <div class="headline">
      <div><h1>${esc(sceneName(j))}</h1>
        <div class="chips">${statusChip(j, pc.online !== false)}<span class="chip cut">${APP[j.app] || esc(j.app)}</span>
          ${j.renderer ? `<span class="chip cut">${esc(j.renderer)}</span>` : ""}<span class="chip cut">${esc(pc.name || "")}</span></div></div>
      <div class="no-print controls job-controls">${jobControls(j, pc)}${remoteBtn(pc, false)}${!active ? `<button class="btn ghost" onclick="window.print()">리포트 인쇄 / PDF</button>` : ""}</div>
    </div>
    ${cmdStatus(d.commands, j.id)}
    <div class="hero">
      <div class="card cut now-frame">${nowPanel}</div>
      ${lastPanel}
      <div class="card cut">${stats}</div>
    </div>
    <div class="progress-row">
      <div class="bar big ${barClass(j)}"><i style="width:${p ?? 0}%"></i></div>
      <div class="legend"><span><i class="sw D"></i>완료 ${count("D")}</span>${active ? `<span><i class="sw R"></i>렌더링 중 ${count("R")}</span><span><i class="sw Q"></i>남음 ${count("Q")}</span>` : (count("N") ? `<span><i class="sw N"></i>렌더링 안 됨 ${count("N")}</span>` : "")}
        ${count("X") ? `<span><i class="sw X"></i>문제 ${count("X")}</span>` : ""}<span class="faint">렌더링 설정: ${esc(frameSpecText(j))}</span></div>
    </div>
    ${strip}
    ${nums.length > 1 ? `<div class="section-title"><h2>프레임</h2><span class="dim" style="font-size:13px">완료된 칸을 누르면 이미지를 볼 수 있어요</span></div>
    <div class="card cut"><div class="grid ${many ? "tiny" : ""}" style="${many ? "--cell:12px;--cellh:12px" : ""}">${cells}</div></div>` : ""}
    <div class="cols">
      <div><div class="section-title"><h2>타임라인</h2></div><div class="card cut">${timeline(d.events)}</div></div>
      <div><div class="section-title"><h2>${active ? "프레임별 렌더링 시간" : "작업 리포트"}</h2></div>
        <div class="card cut">${report(j, nums, secs, active)}</div></div>
    </div>`;
}

function problemReason(events) {
  const e = [...events].reverse().find((x) => x.level === "error" || x.level === "warn");
  if (!e) return "";
  return (e.body || e.title || "").split("\n").slice(1).join(" ") || e.title;
}

function report(j, nums, secs, active) {
  const vals = secs.filter((x) => x > 0);
  let h = "";
  if (!active) {
    h += `<dl class="kv">
      <dt>씬</dt><dd style="word-break:break-all">${esc(j.scene || "-")}</dd>
      <dt>결과</dt><dd>${(RESULT[j.result] || ["-"])[0]}</dd>
      <dt>프레임</dt><dd class="num">${j.done || 0} / ${j.expected ?? "?"}</dd>
      <dt>시작 → 종료</dt><dd class="num">${stamp(j.started)} → ${j.ended ? stamp(j.ended) : "-"}</dd>
      <dt>총 소요</dt><dd>${fmtDur((j.ended || now()) - j.started)}</dd>
      ${vals.length ? `<dt>프레임 시간</dt><dd>평균 ${fmtDur(vals.reduce((a, b) => a + b, 0) / vals.length)} · 최소 ${fmtDur(Math.min(...vals))} · 최대 ${fmtDur(Math.max(...vals))}</dd>` : ""}
      <dt>출력</dt><dd style="word-break:break-all">${(j.outputs || []).map((o) => esc(dir(o))).join("<br>") || "저장 안 함"}</dd>
    </dl>`;
  }
  if (vals.length > 1) {
    const W = 600, H = 150, max = Math.max(...vals), n = secs.length, bw = W / n;
    const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
    const bars = secs.map((s, i) => s > 0 ? `<rect x="${(i * bw).toFixed(2)}" y="${(H - s / max * (H - 10)).toFixed(1)}" width="${Math.max(1, bw - (n < 120 ? 1.5 : 0)).toFixed(2)}" height="${(s / max * (H - 10)).toFixed(1)}" fill="${s > avg * 2 ? "#F5A524" : "#B5D334"}"><title>프레임 ${nums[i]} · ${fmtDur(s)}</title></rect>` : "").join("");
    const ay = (H - avg / max * (H - 10)).toFixed(1);
    h += `<div class="chart" style="margin-top:${active ? 0 : 16}px"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${bars}
      <line x1="0" x2="${W}" y1="${ay}" y2="${ay}" stroke="#ECE51C" stroke-dasharray="4 4" stroke-width="1"/></svg>
      <div class="meta" style="margin-top:6px"><span><i class="sw D"></i>프레임별 시간</span><span><i class="sw" style="background:var(--warn)"></i>평균의 2배 이상</span><span>점선: 평균 ${fmtDur(avg)}</span></div></div>`;
  } else if (active) {
    h += `<div class="empty-note">프레임이 2장 이상 끝나면 그래프가 나와요.</div>`;
  }
  return h;
}

route();
