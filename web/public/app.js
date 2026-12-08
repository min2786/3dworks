// SID RenderFarm · 단일 PC 온라인 렌더팜 대시보드 (빌드 도구 없이 쓰는 순수 JS)
// 화면은 한 단계: 대시보드 한 장 + 렌더링 상세(오른쪽 패널, #/job/<id>)
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const main = $("#main");
const SKEL_MAIN = main.innerHTML;  // index.html 의 불러오는 중 자리 표시
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ic = (name, cls = "") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const APP = { max: "3ds Max", ae: "After Effects" };
const RESULT = {
  ok: ["정상 완료", "ok"], partial: ["중단됨", "warn"], stopped: ["사용자 중지", ""],
  error: ["오류로 중단", "error"], crash: ["강제 종료", "error"], unknown: ["확인 불가", ""],
};
const STATE_NAME = { D: "완료", R: "렌더링 중", Q: "남음", X: "문제", N: "렌더링 안 됨" };

let skew = 0;
const now = () => Date.now() / 1000 + skew;
const pad = (n) => String(n).padStart(2, "0");
function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h}시간 ${m}분`;
  if (m) return `${m}분 ${s}초`;
  return `${s}초`;
}
function durBig(sec) {  // 지표용: 2시간 34분 → [["2","시간"],["34","분"]]
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  return h ? `${h}<small>시간</small> ${m}<small>분</small>` : `${m}<small>분</small>`;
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
function dayStart(offsetDays = 0) { const d = new Date(); d.setHours(0, 0, 0, 0); return Math.floor(d.getTime() / 1000) - offsetDays * 86400; }
const base = (p) => String(p || "").split(/[\\/]/).pop();
const dir = (p) => String(p || "").replace(/[\\/][^\\/]*$/, "");
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

// ------------------------------------------------------------------ PC 앱 최신 버전 (GitHub 릴리스)
let LATEST = null;
const vt = (v) => (String(v || "").match(/\d+/g) || []).slice(0, 3).map(Number);
function isNewer(a, b) { const x = vt(a), y = vt(b); for (let i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; }
fetch("https://api.github.com/repos/min2786/3dworks/releases?per_page=20").then((r) => r.json()).then((list) => {
  for (const r of Array.isArray(list) ? list : []) {
    if (r.draft || r.prerelease || !String(r.tag_name).startsWith("agent-v")) continue;
    const v = r.tag_name.slice(7);
    if (!LATEST || isNewer(v, LATEST.v)) LATEST = { v, url: r.html_url };
  }
}).catch(() => {});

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

// ------------------------------------------------------------------ 상태
const S = {
  view: "home", tab: null, evPage: 0, evGroup: "", evQ: "", evWhen: "all", notify: null,
  pcId: store.get("sid.pc", null), pcs: [], pc: null, d: null, jobs: null, events: null, job: null,
  range: store.get("sid.range", "today"), q: "", filter: "", when: "all", pageJobs: 0, pageEv: 0,
  samples: store.get("sid.samples", []),  // GPU/CPU 사용률 기록 (작은 추이 그래프용)
};
const RANGE = { today: [0, 1, "오늘"], week: [6, 7, "7일"], month: [29, 30, "30일"] };

// 바뀐 곳만 다시 그린다 (이미지 깜빡임·입력 중인 칸 보호)
function put(el, html) { if (el && el.__h !== html) { el.innerHTML = html; el.__h = html; } }

// ------------------------------------------------------------------ 공통 조각
function jobRemaining(j) {
  if (j.status !== "active" || !j.eta) return null;
  return Math.max(0, j.eta - (now() - (j.updated || now())));
}
function pct(j) { return j.expected ? Math.min(100, Math.floor((j.done || 0) * 100 / j.expected)) : null; }
function sceneName(j) {
  const n = base(j.scene) || (j.app === "ae" ? "(저장 안 된 프로젝트)" : "(저장 안 된 씬)");
  const comps = (j.items || []).map((i) => i.name);
  return comps.length && !j.camera ? `${n} · ${comps[0]}${comps.length > 1 ? ` 외 ${comps.length - 1}` : ""}` : n;
}
function statusChip(j, pcOnline = true) {
  if (j.status === "active" && !pcOnline) return `<span class="chip error">PC 연결 끊김</span>`;
  if (j.status === "active") {
    if (j.paused) return `<span class="chip warn">${ic("pause")}일시정지</span>`;
    if (j.warned) return `<span class="chip warn">${ic("alert")}멈춤 의심</span>`;
    return `<span class="chip run"><i class="dot run"></i>렌더링 중</span>`;
  }
  const [t, c] = RESULT[j.result] || ["종료", ""];
  return `<span class="chip ${c}">${c === "ok" ? ic("check") : ""}${t}</span>`;
}
function barClass(j) {
  if (j.status === "active") return j.warned ? "warn" : "";
  return j.result === "ok" ? "done" : j.result === "error" || j.result === "crash" ? "error" : "warn";
}
// 남은 프레임을 저장할 공간이 모자라 보이면 경고 (PC 앱 1.6.7+ 이 보내는 job.disk)
function diskShort(j) {
  const d = j.disk;
  return d && d.need != null && d.free != null && j.status === "active" && d.need > d.free * 0.95 ? d : null;
}
function diskAlert(j) {
  const d = diskShort(j);
  return d ? `<div class="alert error" style="margin-top:12px">${ic("disk")}<span>저장 공간이 모자랄 것 같아요. ${esc(d.drive)} 드라이브에 ${d.free}GB 남았는데, 남은 프레임을 저장하려면 약 ${d.need}GB가 필요해요. 공간을 비우거나 저장 경로를 바꿔 주세요.</span></div>` : "";
}
function warnText(w) {
  return w === "idle" ? "CPU 사용이 멈춘 상태예요. PC에 오류 창이 떠 있는지 확인해 주세요."
    : "새 프레임이 한동안 나오지 않고 있어요.";
}
function liveShot(pc, job) {
  return !!(pc.shot_ts && job && pc.online && (pc.info || {}).shot_kind === "render" && pc.shot_ts >= (job.started || 0) - 5);
}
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
function frameStates(j, n) {
  let st = (j.states || "").padEnd(n, j.status === "active" ? "Q" : "N").slice(0, n);
  if (j.status !== "active") st = st.replace(/[QR]/g, "N");
  return st;
}
function frameSpecText(j) {
  const f = j.frames;
  if (j.expected === 1) return "단일 이미지";
  if (f && f.start != null) return `${f.start}~${f.end}${f.nth > 1 ? `, ${f.nth}프레임마다` : ""} (${j.expected}장)`;
  if (Array.isArray(f)) return `지정 프레임 ${f.length}장`;
  return j.expected ? `${j.expected}프레임` : "";
}

// ------------------------------------------------------------------ 라이트박스 · 모달
function lightbox(src, cap) { const lb = $("#lightbox"); $("img", lb).src = src; $(".lb-cap", lb).textContent = cap || ""; lb.hidden = false; }
$("#lightbox").addEventListener("click", () => { $("#lightbox").hidden = true; });
function closeModal() { const m = $("#modal"); m.hidden = true; m.innerHTML = ""; }
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!$("#lightbox").hidden) { $("#lightbox").hidden = true; return; }
    if (!$("#modal").hidden) { closeModal(); return; }
    if (!$("#drawer").hidden) { closeDrawer(); }
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#search").focus(); }
});
document.addEventListener("click", (e) => {
  const z = e.target.closest("[data-zoom]");
  if (z) { e.preventDefault(); lightbox(z.dataset.zoom, z.dataset.cap); return; }
  const j = e.target.closest("[data-job-open]");
  const inner = e.target.closest("button, a");
  if (j && (!inner || inner === j)) location.hash = `#/job/${j.dataset.jobOpen}`;
});

// ------------------------------------------------------------------ 원격 명령
const CONFIRM = {
  stop: "렌더링을 종료할까요?\n지금까지 저장된 프레임은 그대로 남아요.",
  start: "지금 3ds Max에 열려 있는 씬을 현재 렌더링 설정으로 렌더링할까요?\nPC에서 작업 중이면 렌더링하는 동안 Max를 쓸 수 없어요.",
  continue: "이어서 렌더링할까요?\n같은 씬이 Max에 열려 있어야 하고, 이미 저장된 프레임은 건너뛰어요.",
  rerender: "After Effects 백그라운드 렌더링을 다시 시작할까요?",
};
function cmdBtn(action, label, jobId, cls = "ghost", icon = "") {
  return `<button class="btn ${cls}" data-cmd="${action}" data-job="${esc(jobId || "")}" ${cls.includes("icon") ? `aria-label="${esc(label)}" title="${esc(label)}"` : ""}>${icon ? ic(icon) : ""}${cls.includes("icon") ? "" : label}</button>`;
}
function jobControls(j, pc, compact = false) {
  if (!pc || !pc.online) return "";
  if (j.status === "active") {
    const c = compact ? "icon " : "";
    return (j.paused ? cmdBtn("resume", "재개", j.id, `${c}play`, "play") : cmdBtn("pause", "일시정지", j.id, `${c}ghost`, "pause"))
      + cmdBtn("stop", "렌더링 종료", j.id, `${c}danger`, "stop");
  }
  if (j.result !== "ok" && j.app === "max") return cmdBtn("continue", "이어서 렌더링", j.id, "", "resume");
  if (j.app === "ae") return cmdBtn("rerender", "다시 렌더링", j.id, "ghost", "resume");
  return "";
}
const SILENT = new Set(["sysinfo", "queue_move"]);  // 결과 줄을 따로 보여주지 않는 가벼운 명령
function cmdStatus(cmds, jobId) {
  const c = (cmds || []).filter((x) => !SILENT.has(x.action)).find((x) => !jobId || !x.job_id || x.job_id === jobId);
  if (!c || now() - (c.done_at || c.created) > 300) return "";
  if (c.status === "needs_choice") {
    let info = {};
    try { info = JSON.parse(c.result || "{}"); } catch {}
    const a = (pol) => `data-cmd="start" data-args='${JSON.stringify({ exists: pol })}'`;
    return `<div class="choice"><div><b>출력 폴더에 기존 렌더링 파일이 ${info.count || ""}개 있어요. 어떻게 할까요?</b>
        <div class="dim" style="font-size:12px;overflow-wrap:anywhere">${esc(info.dir || "")}</div></div>
      <div class="ctl"><button class="btn" ${a("backup")}>백업하고 새로 렌더링</button>
        <button class="btn ghost" ${a("skip")}>기존 프레임 건너뛰기</button>
        <button class="btn ghost" ${a("overwrite")}>덮어쓰기</button>
        <button class="btn ghost" data-cancel-cmd="${c.id}">취소</button></div></div>`;
  }
  if (c.status === "cancelled") return "";
  const map = { pending: ["clock", "PC에 전달하는 중", ""], sent: ["clock", "PC가 처리하는 중", ""],
    done: ["check", c.result || "완료", "ok"], failed: ["alert", c.result || "실패", "error"],
    expired: ["alert", "PC가 응답하지 않아 취소됐어요", "error"] };
  const [icon, text, cls] = map[c.status] || ["info", c.status, ""];
  return `<div class="cmdline ${cls}">${ic(icon)}<span>원격 ${esc(c.label)}: ${esc(text)}</span></div>`;
}
document.addEventListener("click", async (e) => {
  const cc = e.target.closest("[data-cancel-cmd]");
  if (cc) { await api(`/api/commands/${cc.dataset.cancelCmd}/cancel`, { method: "POST" }); tick(); return; }
  const b = e.target.closest("[data-cmd]");
  if (!b || !S.pc) return;
  const action = b.dataset.cmd;
  const args = b.dataset.args ? JSON.parse(b.dataset.args) : null;
  if (!args && CONFIRM[action] && !confirm(CONFIRM[action])) return;
  if (args && args.exists === "overwrite" && !confirm("기존 렌더링 파일을 덮어쓸까요? 되돌릴 수 없어요.")) return;
  b.disabled = true;
  try {
    await api(`/api/pcs/${S.pc.id}/commands`, { method: "POST", body: { action, job_id: b.dataset.job || null, args } });
    tick();
  } catch (err) {
    if (err.message !== "login") alert(err.message);
    b.disabled = false;
  }
});

// ------------------------------------------------------------------ 로그인
function showLogin() {
  stopTimer();
  document.body.classList.add("locked");
  $("#logout").hidden = true;
  $("#drawer").hidden = true;
  main.__h = null; main.removeAttribute("aria-busy");
  main.innerHTML = `<form class="login panel" id="loginForm">
    <div class="logo"><img src="/sid_logo_white.png" alt="SID"></div>
    <div class="sub">RenderFarm</div>
    <div class="field"><label for="pw">관리자 비밀번호</label><input id="pw" type="password" autocomplete="current-password" autofocus></div>
    <div class="err" id="loginErr" role="alert"></div>
    <button class="btn" style="width:100%;min-height:44px">로그인</button></form>`;
  $("#synced").innerHTML = "";
  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/login", { method: "POST", body: { password: $("#pw").value } });
      document.body.classList.remove("locked");
      builtView = null;
      main.__h = null; main.innerHTML = SKEL_MAIN; main.setAttribute("aria-busy", "true");
      route();
    } catch (err) { $("#loginErr").textContent = err.message === "login" ? "비밀번호가 맞지 않아요" : err.message; }
  });
}
$("#logout").addEventListener("click", async () => { await fetch("/api/logout"); showLogin(); });

// ------------------------------------------------------------------ 대시보드 뼈대 (한 번만 만든다)
let builtView = null;  // 지금 만들어 둔 화면: home | queue | events | settings:<탭>
function buildDashboard() {
  builtView = "home";
  main.__h = null; main.removeAttribute("aria-busy");
  main.innerHTML = `
    <section class="hello" id="top">
      <div><h1 id="hTitle"></h1><p id="hSub"></p></div>
      <div class="seg" role="tablist" aria-label="통계 기간">
        ${Object.entries(RANGE).map(([k, v]) => `<button role="tab" data-range="${k}">${v[2]}</button>`).join("")}
      </div>
    </section>
    <section class="kpis" id="kpis" aria-label="요약"></section>
    <section class="panel g-now" id="sec-now"></section>
    <section class="panel g-sys" id="sec-system"></section>
    <section class="panel g-pc" id="sec-pc"></section>
    <section class="panel g-queue" id="sec-queue"></section>
    <section class="panel g-events" id="sec-events">
      <div class="ph"><h2>${ic("bell")}이벤트 타임라인</h2><div class="sp"><a class="btn ghost sm" href="#/events">자세히${ic("right")}</a></div></div><div id="evBody"></div></section>
    <section class="panel g-history" id="sec-history">
      <div class="ph"><h2>${ic("history")}렌더링 기록</h2>
        <div class="sp tool">
          <select id="fWhen" aria-label="기간"><option value="all">전체 기간</option><option value="today">오늘</option><option value="week">최근 7일</option></select>
          <select id="fRes" aria-label="결과"><option value="">모든 결과</option><option value="ok">정상 완료</option><option value="problem">문제 있음</option><option value="active">렌더링 중</option></select>
          <button class="btn ghost sm" id="export">${ic("download")}내보내기</button>
        </div></div>
      <div id="histBody"></div></section>`;
  $$("[data-range]").forEach((b) => b.addEventListener("click", () => { S.range = b.dataset.range; store.set("sid.range", S.range); tick(); }));
  $("#fWhen").addEventListener("change", (e) => { S.when = e.target.value; S.pageJobs = 0; tick(); });
  $("#fRes").addEventListener("change", (e) => { S.filter = e.target.value; S.pageJobs = 0; tick(); });
  $("#export").addEventListener("click", exportCsv);
  main.addEventListener("click", (e) => {
    const p = e.target.closest("[data-page-key]");
    if (!p || p.disabled) return;
    S[p.dataset.pageKey] = Math.max(0, Number(p.dataset.page));
    tick();
  });
}
let searchT = null;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchT);
  searchT = setTimeout(() => {
    S.q = e.target.value.trim(); S.pageJobs = 0;
    if (S.view !== "home") { pendingScroll = "sec-history"; location.hash = "#/"; return; }
    tick();
    if (S.q) $("#sec-history")?.scrollIntoView({ block: "start" });
  }, 300);
});

// 메뉴: 같은 화면 안의 구역으로 이동 + 지금 보고 있는 구역 표시
// 누른 메뉴가 곧바로 켜지고, 그 구역이 화면에 보이는 동안은 그대로 유지한다
// (현재 렌더링·시스템처럼 한 줄에 나란히 있는 구역은 스크롤 위치만으로 구분할 수 없어서)
let navPick = null, navLock = 0, pendingScroll = null;
function setNav(sec) {
  $$("[data-sec], [data-view]").forEach((a) => a.classList.toggle("on", S.view === "home" ? a.dataset.sec === sec : a.dataset.view === S.view));
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-sec]");
  if (!a) return;
  e.preventDefault();
  const sec = a.dataset.sec;
  navPick = sec;
  navLock = Date.now() + 1500;  // 부드러운 스크롤이 끝날 때까지 스크롤 감지가 덮어쓰지 않게
  if (S.view !== "home" || location.hash.startsWith("#/job/")) {  // 다른 페이지 → 대시보드로 가서 그 구역으로
    pendingScroll = sec;
    location.hash = "#/";
    return;
  }
  setNav(sec);
  if (sec === "top") window.scrollTo({ top: 0 });
  else document.getElementById(sec)?.scrollIntoView({ block: "start" });
});
function inView(id) {
  const el = document.getElementById(id);
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.bottom > 80 && r.top < innerHeight - 40;
}
function markNav() {
  if (S.view !== "home") { setNav(null); return; }
  if (Date.now() < navLock) { setNav(navPick); return; }
  if (navPick && (navPick === "top" ? window.scrollY < 40 : inView(navPick))) { setNav(navPick); return; }
  navPick = null;
  const ids = ["sec-now", "sec-system", "sec-pc", "sec-queue", "sec-events", "sec-history"];
  let cur = "top", best = -Infinity;
  for (const id of ids) {  // 기준선(140px)을 지난 구역 중 가장 아래 것. 나란히 있으면 왼쪽(앞) 구역
    const el = document.getElementById(id);
    const t = el ? el.getBoundingClientRect().top : Infinity;
    if (t <= 140 && t > best + 1) { best = t; cur = id; }
  }
  if (window.scrollY < 40) cur = "top";
  else if (innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) cur = "sec-history";  // 맨 아래
  if (cur === "sec-pc" || cur === "sec-system") cur = "sec-now";  // 시스템·PC 카드는 현재 렌더링과 같은 줄
  if (cur === "sec-queue" || cur === "sec-events") cur = "sec-history";  // 대기열·이벤트는 메뉴가 따로 페이지로 감
  setNav(cur);
}
window.addEventListener("scroll", markNav, { passive: true });

function pager(key, d) {
  const pages = Math.max(1, Math.ceil((d.total || 0) / (d.per || 8)));
  if (pages <= 1) return "";
  const p = d.page || 0;
  return `<div class="pager">
    <button class="btn ghost icon sm" data-page-key="${key}" data-page="${p - 1}" ${p <= 0 ? "disabled" : ""} aria-label="이전 페이지">${ic("left")}</button>
    <span class="num">${p + 1} / ${pages}</span>
    <button class="btn ghost icon sm" data-page-key="${key}" data-page="${p + 1}" ${p >= pages - 1 ? "disabled" : ""} aria-label="다음 페이지">${ic("right")}</button></div>`;
}

// ------------------------------------------------------------------ 데이터 → 화면
async function loadPc() {
  const ov = await api("/api/overview");
  S.pcs = ov.pcs;
  if (!ov.pcs.length) { renderOnboard(); return null; }
  // 단일 PC 렌더팜: 고른 PC가 없으면 가장 최근에 신호가 온 PC
  let pc = ov.pcs.find((p) => p.id === S.pcId);
  if (!pc) { pc = [...ov.pcs].sort((a, b) => (b.last_seen || 0) - (a.last_seen || 0))[0]; S.pcId = pc.id; store.set("sid.pc", pc.id); }
  return pc;
}
async function dashboard() {
  const pc = await loadPc();
  if (!pc) return;
  if (S.view === "queue") return queuePage(pc);
  if (S.view === "events") return eventsPage(pc);
  if (S.view === "settings") return settingsPage(pc);
  if (builtView !== "home") buildDashboard();
  const [r0] = RANGE[S.range] || RANGE.today;
  const whenSince = S.when === "today" ? dayStart(0) : S.when === "week" ? dayStart(6) : 0;
  const qs = new URLSearchParams({ page: S.pageJobs, ...(S.q ? { q: S.q } : {}), ...(S.filter ? { filter: S.filter } : {}), ...(whenSince ? { since: whenSince } : {}) });
  const [d, jobs, ev] = await Promise.all([
    api(`/api/pcs/${pc.id}?since=${dayStart(r0)}&days=${RANGE[S.range][1]}`),
    api(`/api/pcs/${pc.id}/jobs?${qs}`),
    api(`/api/events?pc=${pc.id}&page=${S.pageEv}`),
  ]);
  const active = d.jobs.find((j) => j.status === "active");
  const job = active ? await api(`/api/jobs/${encodeURIComponent(active.id)}`) : null;
  Object.assign(S, { pc: d.pc, d, jobs, events: ev, job });
  sample(d.pc.info || {});
  renderAll();
}

function sample(info) {
  const g = (info.gpus || [])[0];
  const v = g ? g.util : info.cpu;
  if (v == null) return;
  const last = S.samples[S.samples.length - 1];
  if (last && now() - last[0] < 25) return;  // PC는 30초마다 보냄
  S.samples = [...S.samples.filter((s) => now() - s[0] < 3 * 3600), [now(), v]].slice(-120);
  store.set("sid.samples", S.samples);
}

function renderChrome(pc, active) {  // 모든 페이지 공통: 위쪽 상태, 왼쪽 PC 카드
  const info = pc.info || {};
  $("#topTitle").textContent = pc.name;
  const status = !pc.online ? `<i class="dot err"></i>오프라인` : active ? `<i class="dot run"></i>렌더링 중` : `<i class="dot on"></i>온라인`;
  $("#synced").innerHTML = `${status}<span class="num faint">${clock(now())}</span>`;
  put($("#sidePc"), `<div class="pcbox"><b><i class="dot ${pc.online ? (active ? "run" : "on") : "err"}"></i>${esc(pc.name)}</b>
    <span class="dim" style="font-size:12px">${esc(info.hostname || "")}${info.agent ? ` · v${esc(info.agent)}` : ""}</span>
    ${S.pcs.length > 1 ? `<select id="pcPick" aria-label="PC 바꾸기">${S.pcs.map((p) => `<option value="${esc(p.id)}" ${p.id === pc.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>` : ""}</div>`);
  const pick = $("#pcPick");
  if (pick && !pick.__b) { pick.__b = 1; pick.addEventListener("change", (e) => { S.pcId = e.target.value; store.set("sid.pc", S.pcId); S.pageJobs = S.pageEv = S.evPage = 0; builtView = null; tick(); }); }
}
function renderAll() {
  const { pc, d } = S;
  const info = pc.info || {};
  const active = d.jobs.find((j) => j.status === "active");
  renderChrome(pc, active);
  $("#hTitle").textContent = `${pc.name} 렌더팜`;
  $("#hSub").textContent = pc.online
    ? (active ? `${APP[active.app] || ""}에서 렌더링하고 있어요.` : "대기 중이에요. 대기열이나 Max에서 렌더링을 시작하면 여기에 바로 나와요.")
    : `PC 신호가 ${ago(pc.last_seen)}에 끊겼어요. PC가 켜져 있고 SID 렌더 모니터가 실행 중인지 확인해 주세요.`;
  $$("[data-range]").forEach((b) => b.classList.toggle("on", b.dataset.range === S.range));
  put($("#kpis"), kpis(active));
  put($("#sec-now"), nowPanel(active));
  put($("#sec-system"), sysPanel(info));
  put($("#sec-pc"), pcPanel(pc, info));
  put($("#sec-queue"), queuePanel(pc));
  put($("#evBody"), timeline(S.events.events) + pager("pageEv", S.events));
  put($("#histBody"), jobsTable(S.jobs.jobs) + pager("pageJobs", S.jobs));
  markNav();
  if (pendingScroll) {  // 다른 페이지에서 대시보드 구역 메뉴를 누름
    const sec = pendingScroll; pendingScroll = null;
    requestAnimationFrame(() => { if (sec === "top") window.scrollTo({ top: 0 }); else document.getElementById(sec)?.scrollIntoView({ block: "start" }); });
  }
}

// ---- 지표 띠
function delta(a, b, fmt) {
  if (!b) return a ? `<span class="up">새로</span>` : "";
  const p = Math.round((a - b) * 100 / b);
  if (!p) return "어제와 같음";
  return `<span class="${p > 0 ? "up" : "down"}">${p > 0 ? "▲" : "▼"} ${Math.abs(p)}%</span>`;
}
function spark() {
  const pts = S.samples.slice(-40);
  if (pts.length < 3) return "";
  const W = 84, H = 28, n = pts.length;
  const path = pts.map((p, i) => `${i ? "L" : "M"}${(i * W / (n - 1)).toFixed(1)} ${(H - 2 - p[1] / 100 * (H - 4)).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" aria-hidden="true"><path d="${path}"/></svg>`;
}
function kpis(active) {
  const st = S.d.stats || { done: 0, secs: 0, problems: 0, yday: {} };
  const label = RANGE[S.range][2];
  const prev = S.range === "today" ? "어제" : `이전 ${label}`;
  const q = queueState(S.pc.queue);
  const info = S.pc.info || {};
  const g = (info.gpus || [])[0];
  const live = active ? `<div class="kpi live"><span class="k">${ic("render")}현재 렌더링</span>
      <span class="v">${pct(active) ?? "—"}<small>%</small></span>
      <span class="d">${esc(sceneName(active))}</span></div>`
    : `<div class="kpi"><span class="k">${ic("render")}현재 렌더링</span><span class="v">0<small>작업</small></span>
      <span class="d">${S.pc.online ? "대기 중" : "PC 오프라인"}</span></div>`;
  return live
    + `<div class="kpi"><span class="k">${ic("queue")}대기열</span><span class="v">${q.left}<small>작업</small></span><span class="d">${esc(q.text || "등록된 작업 없음")}</span></div>`
    + `<div class="kpi"><span class="k">${ic("check")}완료 (${label})</span><span class="v">${st.done}<small>작업</small></span><span class="d">${prev} 대비 ${delta(st.done, (st.yday || {}).done)}${st.problems ? ` · <span class="down">문제 ${st.problems}</span>` : ""}</span></div>`
    + `<div class="kpi"><span class="k">${ic("clock")}렌더링 시간 (${label})</span><span class="v">${durBig(st.secs)}</span><span class="d">${prev} 대비 ${delta(st.secs, (st.yday || {}).secs)}</span></div>`
    + `<div class="kpi"><span class="k">${ic("cpu")}${g ? "GPU 사용률" : "CPU 사용률"}</span><span class="v">${g ? g.util : info.cpu != null ? Math.round(info.cpu) : "—"}<small>%</small></span>
      <span class="d">${g ? `${g.temp}°C · 지금` : "지금"}</span>${spark()}</div>`;
}

// ---- 현재 렌더링
function nowPanel(active) {
  const pc = S.pc;
  const head = (right = "") => `<div class="ph"><h2><i class="dot ${active ? (active.paused || active.warned ? "warn" : "run") : pc.online ? "on" : "err"}"></i>현재 렌더링</h2><div class="sp">${right}</div></div>`;
  const cmds = cmdStatus(S.d.commands);
  if (!active) {
    const last = S.d.jobs.find((j) => j.status !== "active");
    const info = pc.info || {};
    const canStart = pc.online && (info.apps || {}).max;
    return head(canStart ? cmdBtn("start", "열린 씬 렌더링 시작", "", "sm play", "play") : "")
      + `<div class="now-media"><div class="idle"><img src="/sid_mark.png" alt="">
          <b style="color:var(--text)">${pc.online ? "렌더링 대기 중" : "PC가 오프라인이에요"}</b>
          <span style="font-size:13px">${pc.online ? (canStart ? "3ds Max에 열린 씬을 바로 렌더링하거나, PC의 렌더링 대기열을 시작하세요." : "3ds Max나 After Effects에서 렌더링을 시작하면 렌더링 창과 진행 상황이 여기에 나와요.") : "PC가 다시 연결되면 자동으로 이어서 보여줘요."}</span></div></div>`
      + (last ? `<div class="lastjob" data-job-open="${esc(last.id)}">${statusChip(last)}<span class="nm">${esc(sceneName(last))}</span><span class="dim num" style="font-size:12px">${ago(last.ended)}</span>${jobControls(last, pc)}</div>` : "")
      + cmds;
  }
  const j = active, d = S.job;
  const shot = liveShot(pc, j);
  const lastSrc = d && d.last_ts ? `/img/last:${j.id}?t=${d.last_ts}` : null;
  const media = shot
    ? `<img src="/img/shot:${pc.id}?t=${pc.shot_ts}" alt="렌더링 창" data-zoom="/img/shot:${pc.id}?t=${pc.shot_ts}" data-cap="렌더링 창 ${stamp(pc.shot_ts)}"><span class="tag r">렌더링 창 ${ago(pc.shot_ts)}</span>`
    : lastSrc ? `<img src="${lastSrc}" alt="최근 완료 프레임" data-zoom="${lastSrc}" data-cap="최근 완료 프레임"><span class="tag r">최근 완료 프레임</span>`
      : `<div class="idle"><span>${j.camera || j.app === "max" && !shot ? "렌더링 창이 보이지 않아요. 창이 가려졌거나 백그라운드(대기열) 렌더링이에요." : "첫 프레임을 기다리는 중이에요."}</span></div>`;
  const p = pct(j), rem = jobRemaining(j);
  const nums = d ? frameNumbers(d.job) : [];
  const states = d ? frameStates(d.job, nums.length) : "";
  const cur = states.indexOf("R");
  const ribbon = nums.length > 1 ? (() => {
    const max = innerWidth < 720 ? 60 : 120, step = Math.ceil(nums.length / max);  // 한 칸 = 프레임 묶음
    let cells = "";
    for (let i = 0; i < nums.length; i += step) {
      const seg = states.slice(i, i + step);
      const s = seg.includes("R") ? "R" : seg.includes("X") ? "X" : /^D+$/.test(seg) ? "D" : seg.includes("Q") ? "Q" : seg.includes("D") ? "D" : seg[0];
      cells += `<i class="${s}"></i>`;
    }
    return `<div class="ribbon" data-job-open="${esc(j.id)}" title="프레임 지도 · 눌러서 자세히">${cells}</div>
      <div class="ribbon-cap"><span>${nums[0]}</span><span>${cur >= 0 ? `프레임 ${nums[cur]} 렌더링 중` : ""}</span><span>${nums[nums.length - 1]}</span></div>`;
  })() : "";
  const stg = j.stage && j.stage.ts && now() - j.stage.ts < 600 ? j.stage : null;
  return head(`<span class="chip">${APP[j.app] || esc(j.app)}</span><button class="btn ghost icon sm" data-job-open="${esc(j.id)}" aria-label="렌더링 상세 보기" title="렌더링 상세">${ic("expand")}</button>`)
    + `<div class="now-media"><span class="tag">${esc(sceneName(j))}${j.camera ? ` · ${esc(j.camera)}` : ""}</span>${media}</div>
    <div class="now-row"><div class="bar ${barClass(j)}"><i style="width:${p ?? 0}%"></i></div>
      <span class="pct">${j.expected ? `${j.done || 0} / ${j.expected} (${p}%)` : `${j.done || 0}프레임`}</span>
      <span class="ctl">${jobControls(j, pc, true)}</span></div>
    <div class="meta">
      <span>${ic("frames")}프레임 <b>${cur >= 0 && j.expected > 1 ? nums[cur] : j.expected === 1 ? "단일" : (j.done || 0)}</b></span>
      <span>${ic("clock")}경과 <b>${fmtDur(now() - j.started)}</b></span>
      ${rem != null && j.expected > 1 && !j.warned ? `<span>${ic("history")}남은 약 <b>${fmtDur(rem)}</b></span><span>${ic("flag")}예상 완료 <b>${clock(now() + rem)}</b></span>` : ""}
      ${j.disk && j.disk.free != null && !diskShort(j) ? `<span title="출력 드라이브 남은 용량${j.disk.need != null ? `, 남은 프레임에 약 ${j.disk.need}GB 필요` : ""}">${ic("disk")}${esc(j.disk.drive)} <b>${Math.round(j.disk.free)}GB</b> 남음</span>` : ""}
    </div>
    ${diskAlert(j)}
    ${stg ? `<div class="stage"><span>${esc(stg.text || "")}</span><span class="num">${stg.pct != null ? Math.round(stg.pct) + "%" : ""}</span><div class="bar"><i style="width:${stg.pct || 0}%"></i></div></div>` : ""}
    ${ribbon}
    ${!pc.online ? `<div class="alert error" style="margin-top:12px">${ic("alert")}<span>렌더링 중에 PC 신호가 끊겼어요 (${ago(pc.last_seen)}). PC가 꺼졌거나 멈췄을 수 있어요.</span></div>`
      : j.paused ? `<div class="alert" style="margin-top:12px">${ic("pause")}<span>원격으로 일시정지된 상태예요. 재개를 누르면 이어서 렌더링해요.</span></div>`
      : j.warned ? `<div class="alert" style="margin-top:12px">${ic("alert")}<span>${warnText(j.warned)}</span></div>` : ""}
    ${cmds}`;
}

// ---- 시스템 리소스
function gauge(label, v, sub) {
  const r = 40, c = 2 * Math.PI * r, arc = c * 0.75, val = Math.max(0, Math.min(100, v || 0));
  return `<div class="gauge"><svg viewBox="0 0 100 100" role="img" aria-label="${label} ${Math.round(val)}%">
      <circle class="tr" cx="50" cy="50" r="${r}" stroke-dasharray="${arc} ${c}" transform="rotate(135 50 50)"/>
      <circle class="val ${val > 90 ? "hot" : ""}" cx="50" cy="50" r="${r}" stroke-dasharray="${arc * val / 100} ${c}" transform="rotate(135 50 50)"/></svg>
    <div class="lbl"><b>${v == null ? "—" : Math.round(val)}<small style="font-size:12px">%</small></b><span>${label}</span></div>
    <div class="sub">${sub || "&nbsp;"}</div></div>`;
}
function sysPanel(info) {
  const g = (info.gpus || [])[0];
  const ram = info.ram;
  const disks = (info.disks || []).map((dk) => {
    const used = dk.total ? 100 - dk.free * 100 / dk.total : 0;
    return `<div class="disk"><span class="num">${esc(dk.drive.replace(":", ""))}</span><div class="bar ${used > 90 ? "warn" : ""}"><i style="width:${used}%"></i></div>
      <span class="n">${Math.round(dk.free)}GB 남음</span></div>`;
  }).join("");
  const apps = info.apps || {};
  const app = (key, label, code) => `<div class="app-pill ${apps[key] ? "on" : ""}"><span class="ico ${key}">${code}</span><span>${label}<small>${apps[key] ? "실행 중" : "꺼짐"}</small></span></div>`;
  const ts = info.ts || S.pc.last_seen;
  const busy = sysBusy && now() < sysBusy.until && (info.ts || 0) <= sysBusy.from;
  const head = S.pc.online
    ? `<button class="chip refresh ${busy ? "spin" : ""}" data-sysref title="눌러서 지금 새로고침 (자동: 30초마다)" ${busy ? "disabled" : ""}>${ic("resume")}<span>${busy ? "새로고침 중" : `${ts ? ago(ts) : ""} · 30초마다 갱신`}</span></button>`
    : `<span class="chip">오프라인</span>`;
  return `<div class="ph"><h2>${ic("cpu")}시스템 리소스</h2><div class="sp">${head}</div></div>
    <div class="gauges">${gauge("CPU", info.cpu)}${gauge("GPU", g ? g.util : null, g ? `${g.temp}°C` : "")}${gauge("RAM", ram ? ram.used * 100 / ram.total : null, ram ? `${ram.used}/${ram.total}GB` : "")}</div>
    ${disks ? `<div class="disks">${disks}</div>` : ""}
    <div class="apps">${app("max", "3ds Max", "3")}${app("ae", "After Effects", "Ae")}</div>`;
}

let sysBusy = null;  // {from, until}: 새로고침을 누른 뒤 새 값이 올 때까지 표시
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-sysref]");
  if (!b || !S.pc) return;
  sysBusy = { from: (S.pc.info || {}).ts || now(), until: now() + 15 };
  put($("#sec-system"), sysPanel(S.pc.info || {}));
  try {
    await api(`/api/pcs/${S.pc.id}/commands`, { method: "POST", body: { action: "sysinfo" } });
  } catch (err) { sysBusy = null; if (err.message !== "login") alert(err.message); }
  // PC는 4초마다 명령을 확인하고 바로 새 값을 보낸다 → 잠깐씩 빨리 확인
  for (const ms of [3000, 6000, 9000, 13000]) setTimeout(() => { if (sysBusy) tick(); }, ms);
  setTimeout(() => { sysBusy = null; tick(); }, 15500);
});

// ---- PC 상태
function pcPanel(pc, info) {
  const g = (info.gpus || [])[0];
  const ver = info.agent ? (LATEST && isNewer(LATEST.v, info.agent)
    ? `<a class="chip warn" href="${esc(LATEST.url)}" target="_blank" rel="noopener">v${esc(info.agent)} → v${esc(LATEST.v)}</a>` : `<span class="num">v${esc(info.agent)}</span>`) : "—";
  return `<div class="ph"><h2>${ic("remote")}PC 상태</h2><div class="sp"><span class="chip ${pc.online ? "ok" : "error"}"><i class="dot ${pc.online ? "on" : "err"}"></i>${pc.online ? "온라인" : "오프라인"}</span></div></div>
    <div class="pcwrap"><dl class="kv">
      <dt>${ic("remote")}컴퓨터</dt><dd>${esc(info.hostname || pc.name)}</dd>
      ${info.os ? `<dt>${ic("info")}운영체제</dt><dd>${esc(info.os)}</dd>` : ""}
      ${g ? `<dt>${ic("cpu")}GPU</dt><dd>${esc(g.name.replace(/^NVIDIA (GeForce )?/, ""))}${g.mem_total ? ` · ${g.mem}/${g.mem_total}GB` : ""}</dd>` : ""}
      ${info.ram ? `<dt>${ic("frames")}메모리</dt><dd class="num">${info.ram.total}GB</dd>` : ""}
      <dt>${ic("clock")}마지막 신호</dt><dd>${ago(pc.last_seen)}</dd>
      <dt>${ic("download")}PC 앱</dt><dd>${ver}</dd>
    </dl>
    <div>${pc.remote_url ? `<a class="btn ghost remote" href="${esc(pc.remote_url)}" target="_blank" rel="noopener">${ic("remote")}원격 제어 (SID Remote)${ic("external")}</a>`
      : `<a class="btn ghost remote" href="#/settings">${ic("link")}SID Remote 주소 연결하기</a><div class="remote-hint">주소를 넣으면 여기서 바로 원격 제어 화면을 열 수 있어요.</div>`}</div></div>`;
}

// ---- 렌더링 대기열
const Q_STATUS = { waiting: ["대기", ""], rendering: ["렌더링 중", "run"], done: ["완료", "ok"], failed: ["실패", "error"], skipped: ["건너뜀", "warn"], stopped: ["중지됨", ""] };
function queueTasks(q) { return (q && q.files || []).flatMap((f) => f.tasks.filter((t) => t.enabled).map((t) => ({ f, t }))); }
function queueState(q) {
  const tasks = queueTasks(q);
  const left = tasks.filter((x) => x.t.status === "waiting" || x.t.status === "rendering").length;
  const done = tasks.filter((x) => x.t.status === "done").length;
  if (!q || !q.running) return { text: tasks.length ? `${tasks.length}건 · 시작 전` : "", cls: "", left, done, total: tasks.length };
  if (q.paused) return { text: `일시정지 · 남은 ${left}건`, cls: "warn", left, done, total: tasks.length };
  if (!q.in_window) return { text: `예약 대기 · ${(q.schedule || {}).start || ""} 시작`, cls: "", left, done, total: tasks.length };
  return { text: `진행 중 · ${done}/${tasks.length}건 완료`, cls: "run", left, done, total: tasks.length };
}
function queuePanel(pc) {
  const q = pc.queue;
  const files = (q && q.files) || [];
  const st = queueState(q);
  const ctl = !pc.online || !files.length ? "" : q.running && !q.paused
    ? `<button class="btn ghost sm" data-cmd="queue_pause">${ic("pause")}대기열 일시정지</button>`
    : st.left ? `<button class="btn sm play" data-cmd="queue_resume">${ic("play")}${q.paused ? "대기열 다시 시작" : "대기열 시작"}</button>` : "";
  const head = `<div class="ph"><h2>${ic("queue")}렌더링 대기열 <span class="dim num">${st.left || ""}</span></h2>
    <div class="sp">${st.text ? `<span class="chip ${st.cls}">${esc(st.text)}</span>` : ""}${ctl}<a class="btn ghost sm" href="#/queue">자세히${ic("right")}</a></div></div>`;
  if (!files.length) return head + `<div class="empty-note">대기열이 비어 있어요. PC의 트레이 아이콘을 오른쪽 클릭하고 '렌더링 대기열'에서 .max 파일을 추가하면 순서대로 백그라운드 렌더링해요.</div>`;
  const mv = (f, dd, name) => pc.online ? `<button class="btn ghost icon sm" aria-label="${dd < 0 ? "위로" : "아래로"}" data-cmd="queue_move" data-args='${JSON.stringify({ file: f.id, dir: dd })}'>${ic(name)}</button>` : "";
  return head + `<div class="qlist">${files.map((f, i) => {
    const tasks = f.tasks.filter((t) => t.enabled);
    const bad = f.scan === "failed" ? "error" : f.warnings && f.warnings.length ? "warn" : "";
    return `<div class="qfile"><span class="qnum">${i + 1}</span>
      <div class="qname"><b>${esc(f.name)}</b><div class="qpath">${esc(f.path)}</div>
        ${f.check ? `<div class="qcheck ${bad || (f.scan === "done" ? "ok-t" : "")}">${esc(f.check.replace(/^[^\p{L}\p{N}]+/u, ""))}${f.warnings && f.warnings.length > 1 ? ` 외 ${f.warnings.length - 1}건` : ""}</div>` : ""}
        ${tasks.length ? `<div class="qtasks">${tasks.map((t) => {
          const [lbl, cls] = Q_STATUS[t.status] || [t.status, ""];
          const open = t.job && t.status !== "waiting" ? `data-job-open="${esc(pc.id)}.${esc(t.job)}" style="cursor:pointer"` : "";
          return `<div class="qtask" ${open}><span class="chip ${cls}">${lbl}</span><span class="cam">${ic("camera")}${esc(t.camera || "현재 뷰")}</span>
            <span class="dim num">${esc(t.frames)}</span>${t.eta ? `<span class="dim">약 ${fmtDur(t.eta)}</span>` : ""}
            ${t.message ? `<span class="msg">${esc(t.message)}</span>` : ""}</div>`;
        }).join("")}</div>` : `<div class="qcheck">렌더링할 카메라가 체크되지 않았어요</div>`}</div>
      <span class="qmove">${i > 0 ? mv(f, -1, "up") : ""}${i < files.length - 1 ? mv(f, 1, "down") : ""}</span></div>`;
  }).join("")}</div><div class="qnote">파일 추가, 카메라·프레임·저장경로 편집은 PC의 '렌더링 대기열' 창에서 해요.</div>`;
}

// ---- 렌더링 기록
function jobsTable(jobs) {
  if (!jobs.length) return `<div class="empty-note">${S.q || S.filter || S.when !== "all" ? "조건에 맞는 렌더링 기록이 없어요." : "아직 렌더링 기록이 없어요."}</div>`;
  return `<table class="list"><thead><tr><th>시작</th><th>프로그램</th><th>파일</th><th>프레임</th><th>소요 시간</th><th>결과</th><th><span class="sr">저장 폴더</span></th></tr></thead><tbody>
    ${jobs.map((j) => `<tr data-job-open="${esc(j.id)}" tabindex="0">
      <td class="when num">${stamp(j.started)}</td><td class="prog">${APP[j.app] || esc(j.app)}</td>
      <td class="fn" title="${esc(j.scene || "")}">${esc(sceneName(j))}${j.camera ? `<small>${esc(j.camera)}</small>` : ""}</td>
      <td class="fr num">${j.expected === 1 ? "1장" : `${j.done || 0} / ${j.expected ?? "?"}`}</td>
      <td class="du">${fmtDur((j.ended || now()) - j.started)}</td><td class="res">${statusChip(j)}</td>
      <td class="cp">${copyBtn((j.outputs || [])[0])}</td></tr>`).join("")}</tbody></table>`;
}
document.addEventListener("keydown", (e) => {
  const tr = e.target.closest && e.target.closest("tr[data-job-open]");
  if (tr && e.key === "Enter") location.hash = `#/job/${tr.dataset.jobOpen}`;
});
async function exportCsv() {
  const b = $("#export");
  b.disabled = true;
  try {
    const rows = [["시작", "종료", "프로그램", "파일", "카메라", "완료 프레임", "전체 프레임", "소요(초)", "결과"]];
    const whenSince = S.when === "today" ? dayStart(0) : S.when === "week" ? dayStart(6) : 0;
    for (let page = 0; page < 50; page++) {
      const qs = new URLSearchParams({ page, per: 200, ...(S.q ? { q: S.q } : {}), ...(S.filter ? { filter: S.filter } : {}), ...(whenSince ? { since: whenSince } : {}) });
      const r = await api(`/api/pcs/${S.pc.id}/jobs?${qs}`);
      for (const j of r.jobs) {
        rows.push([new Date(j.started * 1000).toLocaleString("ko-KR"), j.ended ? new Date(j.ended * 1000).toLocaleString("ko-KR") : "",
          APP[j.app] || j.app, j.scene || "", j.camera || "", j.done || 0, j.expected ?? "", Math.round((j.ended || now()) - j.started),
          j.status === "active" ? "렌더링 중" : (RESULT[j.result] || ["종료"])[0]]);
      }
      if ((page + 1) * 200 >= r.total) break;
    }
    const csv = "﻿" + rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\r\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const t = new Date();
    a.download = `렌더링기록_${S.pc.name}_${t.getFullYear()}${pad(t.getMonth() + 1)}${pad(t.getDate())}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  } catch (err) { if (err.message !== "login") alert(err.message); }
  b.disabled = false;
}

// ---- 저장 폴더 경로 복사
function copyBtn(out) {
  if (!out) return "";
  const d = dir(out).replace(/\//g, "\\");  // Windows 탐색기에 바로 붙여 넣을 수 있게
  return `<button class="btn ghost icon sm copy" data-copy="${esc(d)}" aria-label="저장 폴더 경로 복사" title="저장 폴더 경로 복사: ${esc(d)}">${ic("copy")}</button>`;
}
function toast(text) {
  let t = $("#toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; t.className = "toast"; t.setAttribute("role", "status"); document.body.appendChild(t); }
  t.textContent = text;
  t.classList.add("on");
  clearTimeout(t.__t);
  t.__t = setTimeout(() => t.classList.remove("on"), 2200);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-copy]");
  if (!b) return;
  e.stopPropagation();
  const text = b.dataset.copy;
  try { await navigator.clipboard.writeText(text); }
  catch {  // 보안 연결이 아니거나 권한이 없을 때
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch {}
    ta.remove();
  }
  toast(`저장 폴더 경로를 복사했어요: ${text}`);
}, true);

// ---- 이벤트 타임라인
function evIcon(e) {
  if (e.level === "error") return ["error", "alert"];
  if (e.level === "warn") return ["warn", "alert"];
  if (e.kind === "start") return ["run", "play"];
  if (e.level === "ok" || e.kind === "ok") return ["ok", "check"];
  if (e.kind === "command") return ["", "remote"];
  return ["", "info"];
}
function timeline(events) {
  if (!events.length) return `<div class="empty-note">아직 이벤트가 없어요.</div>`;
  let lastDay = "";
  return `<ul class="tl">${events.map((e) => {
    const lines = String(e.body || "").split("\n").filter(Boolean);
    const title = esc(String(e.title || "").replace(/^[^\p{L}\p{N}]+/u, "").replace(/ · [^·]*$/, ""));
    const [cls, icon] = evIcon(e);
    const d = new Date(e.ts * 1000), day = `${d.getMonth() + 1}월 ${d.getDate()}일`;
    const dayRow = day !== lastDay && (lastDay || d.toDateString() !== new Date().toDateString()) ? `<li><span class="day">${day}</span></li>` : "";
    lastDay = day;
    return `${dayRow}<li><span class="t">${clock(e.ts)}</span><span class="ic ${cls}">${ic(icon)}</span>
      <div class="c">${e.job_id ? `<a href="#/job/${esc(e.job_id)}"><b>${title}</b></a>` : `<b>${title}</b>`}
      ${lines.length ? `<div class="bd">${esc(lines.slice(0, 3).join("\n"))}</div>` : ""}</div></li>`;
  }).join("")}</ul>`;
}

// ---- 설정
async function pairCode(box, name) {
  const r = await api("/api/pcs/pair", { method: "POST", body: { name } });
  box.innerHTML = `<span class="code">${r.code}</span>
    <span>PC 앱 트레이 메뉴 → 설정에서 대시보드 주소 <b class="num" style="color:var(--text)">${esc(location.origin)}</b>와 이 코드를 넣으세요. <span id="cd" class="num"></span> 동안 쓸 수 있어요.</span>`;
  const cd = () => { const s = Math.max(0, r.expires - now()); const el = $("#cd", box); if (el) { el.textContent = `${Math.floor(s / 60)}:${pad(Math.floor(s % 60))}`; if (s > 0) setTimeout(cd, 1000); } };
  cd();
}

// ---- 첫 연결
function renderOnboard() {
  builtView = "onboard";
  S.pc = null;
  $("#topTitle").textContent = "PC 연결";
  $("#synced").innerHTML = `<i class="dot"></i>연결된 PC 없음`;
  put($("#sidePc"), "");
  if ($("#onboard")) return;
  main.__h = null; main.removeAttribute("aria-busy");
  main.innerHTML = `<section class="panel onboard" id="onboard">
    <img src="/sid_mark.png" alt="">
    <h1>렌더링 PC를 연결하세요</h1>
    <p class="dim">이 대시보드는 PC 한 대를 위한 온라인 렌더팜이에요. 연결하면 렌더링 진행, 대기열, 알림을 어디서든 볼 수 있어요.</p>
    <ol><li>렌더링 PC에 SID 렌더 모니터(SIDRenderMonitor-Setup.exe)를 설치해요.</li>
      <li>아래에서 연결 코드를 만들어요.</li>
      <li>PC 트레이 아이콘 → 설정에 대시보드 주소와 연결 코드를 넣어요.</li></ol>
    <form id="obForm"><input class="field" id="obName" placeholder="PC 이름 (예: 렌더링 PC)" aria-label="PC 이름" style="height:44px;background:var(--raised);border:1px solid var(--line-2);border-radius:10px;padding:0 12px">
      <button class="btn" style="min-height:44px">연결 코드 만들기</button></form>
    <div class="pair" id="obCode" style="justify-content:center;border:0"></div></section>`;
  $("#obForm").addEventListener("submit", (e) => { e.preventDefault(); pairCode($("#obCode"), $("#obName").value); });
}

// ------------------------------------------------------------------ 페이지: 렌더링 대기열 · 이벤트 · 설정
// 왼쪽 메뉴를 누르면 오른쪽 화면이 그 페이지로 바뀐다 (대시보드는 그대로)
const SKEL_PAGE = `<div class="skel page-skel" style="grid-column:1/-1" aria-busy="true" aria-label="불러오는 중">
  <i class="sk" style="height:30px;width:240px;border-radius:8px"></i><i class="sk" style="height:16px;width:420px;border-radius:6px"></i>
  <i class="sk" style="height:64px;border-radius:14px;margin-top:10px"></i><i class="sk" style="height:220px;border-radius:16px"></i><i class="sk" style="height:220px;border-radius:16px"></i></div>`;
function pageShell(view, title, sub, right = "") {
  if (builtView !== view) {
    builtView = view;
    main.__h = null; main.removeAttribute("aria-busy");
    main.innerHTML = `<section class="pagehead"><div><h1>${title}</h1><p id="pageSub" class="dim"></p></div><div class="sp" id="pageRight"></div></section>
      <div class="pagebody" id="pageBody"></div>`;
  }
  put($("#pageSub"), sub);
  put($("#pageRight"), right);
  return $("#pageBody");
}

// ---- 렌더링 대기열 페이지
async function queuePage(pc0) {
  const d = await api(`/api/pcs/${pc0.id}?since=${dayStart(0)}`);
  const pc = d.pc;
  S.pc = pc; S.d = d;
  const active = d.jobs.find((j) => j.status === "active");
  renderChrome(pc, active);
  setNav();
  const q = pc.queue;
  const files = (q && q.files) || [];
  const st = queueState(q);
  const allTasks = files.flatMap((f) => f.tasks);
  const on = allTasks.filter((t) => t.enabled);
  const etaSum = on.filter((t) => t.status === "waiting").reduce((a, t) => a + (t.eta || 0), 0);
  const sched = q && q.schedule && q.schedule.mode === "window" ? `예약 시간대 ${q.schedule.start}~${q.schedule.end}${q.in_window ? " (지금 렌더링 가능)" : " (지금은 대기)"}` : "등록하면 바로 렌더링";
  const ctl = !pc.online || !files.length ? "" : q.running && !q.paused
    ? `<button class="btn ghost" data-cmd="queue_pause">${ic("pause")}대기열 일시정지</button>`
    : st.left ? `<button class="btn play" data-cmd="queue_resume">${ic("play")}${q.paused ? "대기열 다시 시작" : "대기열 시작"}</button>` : "";
  const body = pageShell("queue", "렌더링 대기열",
    files.length ? `${esc(st.text || "시작 전")} · ${esc(sched)}` : "PC의 '렌더링 대기열' 창에 등록한 파일이 순서대로 백그라운드 렌더링돼요.",
    `${st.text ? `<span class="chip ${st.cls}">${esc(st.text)}</span>` : ""}${ctl}`);
  if (!files.length) {
    put(body, `<div class="panel empty-big">${ic("queue")}<b>대기열이 비어 있어요</b>
      <span>PC 트레이 아이콘을 오른쪽 클릭하고 '렌더링 대기열…'을 열어 .max 파일을 끌어다 놓으면 여기에 나타나요.</span></div>`);
    return;
  }
  const mv = (f, dd, name) => pc.online ? `<button class="btn ghost icon sm" aria-label="${dd < 0 ? "위로" : "아래로"}" data-cmd="queue_move" data-args='${JSON.stringify({ file: f.id, dir: dd })}'>${ic(name)}</button>` : "";
  const stat = (label, v, sub = "") => `<div class="qs"><span class="dim">${label}</span><b class="num">${v}</b>${sub ? `<small class="faint">${sub}</small>` : ""}</div>`;
  put(body, `<div class="qstats panel">
      ${stat("파일", files.length)}${stat("렌더링할 작업", on.length, allTasks.length > on.length ? `제외 ${allTasks.length - on.length}` : "")}
      ${stat("완료", on.filter((t) => t.status === "done").length)}${stat("남음", st.left)}
      ${stat("문제", on.filter((t) => t.status === "failed" || t.status === "skipped").length)}
      ${stat("남은 예상 시간", etaSum ? fmtDur(etaSum) : "—", etaSum ? "이전 렌더링 기준" : "")}</div>
    ${files.map((f, i) => {
      const bad = f.scan === "failed" ? "error" : f.warnings && f.warnings.length ? "warn" : "";
      return `<section class="panel qcard">
        <div class="qcard-h"><span class="qnum">${i + 1}</span>
          <div class="qname"><b>${esc(f.name)}</b><div class="qpath">${esc(f.path)}${copyBtn(f.path)}</div></div>
          <span class="qmove">${i > 0 ? mv(f, -1, "up") : ""}${i < files.length - 1 ? mv(f, 1, "down") : ""}</span></div>
        <div class="qcheck ${bad || (f.scan === "done" ? "ok-t" : "")}">${esc(String(f.check || "").replace(/^[^\p{L}\p{N}]+/u, ""))}</div>
        ${(f.warnings || []).length > 1 ? `<ul class="qwarn">${f.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
        <table class="list qtable"><thead><tr><th>렌더링</th><th>카메라</th><th>프레임</th><th>상태</th><th>예상 시간</th><th>메모</th></tr></thead><tbody>
        ${f.tasks.map((t) => {
          const [lbl, cls] = Q_STATUS[t.status] || [t.status, ""];
          const open = t.job && t.status !== "waiting" && t.enabled;
          return `<tr class="${t.enabled ? "" : "off"}" ${open ? `data-job-open="${esc(pc.id)}.${esc(t.job)}" tabindex="0"` : ""}>
            <td class="inc">${t.enabled ? `<span class="chip ok">${ic("check")}포함</span>` : `<span class="chip">제외</span>`}</td>
            <td class="cam">${ic("camera")}${esc(t.camera || "현재 뷰")}</td>
            <td class="num">${esc(t.frames)}</td>
            <td>${t.enabled ? `<span class="chip ${cls}">${lbl}</span>` : "—"}</td>
            <td>${t.eta && t.enabled ? `약 ${fmtDur(t.eta)}` : "—"}</td>
            <td class="msg">${esc(t.message || "")}</td></tr>`;
        }).join("")}</tbody></table></section>`;
    }).join("")}
    <p class="faint pagenote">파일 추가, 카메라 포함·제외, 프레임·저장경로 편집은 PC의 '렌더링 대기열' 창에서 해요. 여기서는 순서 변경과 일시정지·다시 시작을 할 수 있어요.</p>`);
}

// ---- 이벤트 페이지
const EV_GROUPS = [["", "전체"], ["problem", "문제"], ["done", "완료"], ["start", "시작"], ["remote", "원격 제어"], ["system", "PC·시스템"]];
async function eventsPage(pc0) {
  const whenSince = S.evWhen === "today" ? dayStart(0) : S.evWhen === "week" ? dayStart(6) : 0;
  const qs = new URLSearchParams({ pc: pc0.id, page: S.evPage, per: 20, ...(S.evGroup ? { group: S.evGroup } : {}),
    ...(S.evQ ? { q: S.evQ } : {}), ...(whenSince ? { since: whenSince } : {}) });
  const ev = await api(`/api/events?${qs}`);
  renderChrome(pc0, (pc0.active || [])[0]);
  setNav();
  const first = builtView !== "events";
  const body = pageShell("events", "이벤트", `렌더링 시작·완료·문제, 원격 제어, PC 연결 기록이 시간순으로 쌓여요. 모두 ${ev.total}건`);
  if (first) {
    body.innerHTML = `<div class="evtools panel">
        <div class="seg" role="tablist" aria-label="이벤트 종류">${EV_GROUPS.map(([k, v]) => `<button role="tab" data-evg="${k}">${v}</button>`).join("")}</div>
        <select id="evWhen" aria-label="기간"><option value="all">전체 기간</option><option value="today">오늘</option><option value="week">최근 7일</option></select>
        <label class="evsearch">${ic("search")}<input id="evQ" type="search" placeholder="파일 이름·내용으로 찾기" value="${esc(S.evQ)}"></label></div>
      <div id="evList"></div>`;
    $$("[data-evg]").forEach((b) => b.addEventListener("click", () => { S.evGroup = b.dataset.evg; S.evPage = 0; tick(); }));
    $("#evWhen").value = S.evWhen;
    $("#evWhen").addEventListener("change", (e) => { S.evWhen = e.target.value; S.evPage = 0; tick(); });
    let t = null;
    $("#evQ").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { S.evQ = e.target.value.trim(); S.evPage = 0; tick(); }, 300); });
    body.addEventListener("click", (e) => {
      const p = e.target.closest("[data-page-key]");
      if (!p || p.disabled) return;
      S[p.dataset.pageKey] = Math.max(0, Number(p.dataset.page)); tick(); window.scrollTo({ top: 0 });
    });
  }
  $$("[data-evg]").forEach((b) => b.classList.toggle("on", b.dataset.evg === S.evGroup));
  put($("#evList"), evDetail(ev.events) + pager("evPage", ev));
}
function evDetail(events) {
  if (!events.length) return `<div class="panel empty-big">${ic("bell")}<b>조건에 맞는 이벤트가 없어요</b></div>`;
  const days = new Map();
  for (const e of events) {
    const d = new Date(e.ts * 1000);
    const key = `${d.getMonth() + 1}월 ${d.getDate()}일 (${"일월화수목금토"[d.getDay()]})${d.toDateString() === new Date().toDateString() ? " · 오늘" : ""}`;
    if (!days.has(key)) days.set(key, []);
    days.get(key).push(e);
  }
  const sec = (ts) => { const d = new Date(ts * 1000); return `${clock(ts)}:${pad(d.getSeconds())}`; };
  const levelName = { error: ["문제", "error"], warn: ["주의", "warn"], ok: ["완료", "ok"], info: ["알림", ""] };
  return [...days.entries()].map(([day, list]) => `<section class="panel evday"><h2>${day}<span class="faint num">${list.length}건</span></h2>
    <ul class="evlist">${list.map((e) => {
      const [cls, icon] = evIcon(e);
      const [lv, lc] = levelName[e.level] || ["", ""];
      const title = esc(String(e.title || "").replace(/^[^\p{L}\p{N}]+/u, "").replace(/ · [^·]*$/, ""));
      const lines = String(e.body || "").split("\n").filter((x) => x && !x.startsWith("🔗"));
      const jobName = e.job_scene ? base(e.job_scene) + (e.job_camera ? ` · ${e.job_camera}` : "") : "";
      return `<li class="evrow"><span class="t num">${sec(e.ts)}</span><span class="ic ${cls}">${ic(icon)}</span>
        <div class="c"><div class="evtitle"><b>${title}</b>${lv && lc ? `<span class="chip ${lc}">${lv}</span>` : ""}</div>
          ${lines.length ? `<div class="bd">${esc(lines.join("\n"))}</div>` : ""}
          ${e.job_id ? `<a class="evjob" href="#/job/${esc(e.job_id)}">${ic(e.job_app === "ae" ? "render" : "frames")}${esc(jobName || "렌더링 상세")}${ic("right")}</a>` : ""}</div></li>`;
    }).join("")}</ul></section>`).join("");
}

// ---- 설정 페이지
const SET_TABS = [["general", "일반", "settings"], ["notify", "알림", "bell"], ["security", "보안", "lock"]];
const KIND_INFO = [
  ["start", "렌더링 시작", "렌더링이 시작되면 씬 이름과 프레임 범위를 보내요."],
  ["progress", "진행률", "정해 둔 간격마다 진행률과 남은 시간을 보내요."],
  ["done", "렌더링 완료", "정상으로 끝나면 마지막 프레임 이미지와 함께 보내요."],
  ["problem", "오류·강제 종료", "오류로 멈추거나, 프로그램이 꺼지거나, 프레임이 빠졌을 때 보내요."],
  ["user_stop", "사용자 중지", "PC나 웹에서 직접 렌더링을 멈췄을 때 보내요."],
  ["stall", "멈춤 의심", "한동안 새 프레임이 안 나오거나 CPU가 멈췄을 때, 다시 진행될 때 보내요."],
  ["disk", "저장 공간 부족", "출력 드라이브 용량이 모자라거나 모자랄 것 같을 때 보내요."],
  ["queue", "렌더링 대기열", "대기열 항목을 건너뛰었거나 대기열이 다 끝났을 때 보내요."],
  ["offline", "PC 연결 끊김", "렌더링 중에 PC 신호가 끊기거나 다시 연결됐을 때 보내요."],
  ["update", "PC 앱 업데이트", "새 버전 설치를 시작하거나 끝냈을 때 보내요."],
  ["command", "원격 제어 결과", "웹에서 보낸 일시정지·종료 같은 명령의 결과를 보내요."],
];
async function settingsPage(pc0) {
  const d = await api(`/api/pcs/${pc0.id}?since=${dayStart(0)}`);
  const pc = d.pc;
  S.pc = pc; S.d = d;
  const active = d.jobs.find((j) => j.status === "active");
  renderChrome(pc, active);
  setNav();
  const tab = S.tab || "general";
  const view = `settings:${tab}`;
  if (builtView !== view) {
    builtView = null;
    const body = pageShell("settings", "설정", "PC 연결, 알림, 관리자 비밀번호를 관리해요.");
    builtView = view;
    body.innerHTML = `<nav class="tabs" aria-label="설정 메뉴">${SET_TABS.map(([k, v, i]) => `<a href="#/settings${k === "general" ? "" : "/" + k}" class="${k === tab ? "on" : ""}" ${k === tab ? 'aria-current="page"' : ""}>${ic(i)}${v}</a>`).join("")}</nav>
      <div id="setBody"></div>`;
    if (tab === "general") setGeneral(pc);
    else if (tab === "notify") await setNotify(pc);
    else setSecurity();
  }
  if (tab === "notify") notifyApplied(pc);
}
function setGeneral(pc) {
  $("#setBody").innerHTML = `<section class="panel setcard"><h2>PC</h2>
      <form id="setForm" class="set-grid">
        <div class="field"><label for="sName">PC 이름</label><input id="sName" name="name" value="${esc(pc.name)}"></div>
        <div class="field"><label for="sRemote">SID Remote 접속 주소</label><input id="sRemote" name="remote_url" placeholder="https://" value="${esc(pc.remote_url || "")}"></div>
        <div class="set-actions"><button class="btn">${ic("check")}저장</button></div>
      </form><div class="err" id="setMsg" style="color:var(--dim);margin-top:6px"></div></section>
    <section class="panel setcard"><h2>PC 다시 연결</h2>
      <div class="pair" id="pairBox" style="margin:0;padding:0;border:0"><span>PC를 바꾸거나 다시 연결해야 하면 연결 코드를 만들어 PC 앱 설정 창에 입력하세요.</span>
        <button class="btn ghost sm" id="mkCode">${ic("link")}연결 코드 만들기</button></div></section>
    <section class="panel setcard danger-zone"><h2>PC 연결 끊기</h2>
      <p class="dim">이 PC의 연결을 끊고 렌더링 기록·이벤트·이미지를 모두 지워요. 되돌릴 수 없어요.</p>
      <button type="button" class="btn danger" id="pcDel">${ic("trash")}PC 연결 끊기</button></section>`;
  $("#setForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    await api(`/api/pcs/${pc.id}`, { method: "PATCH", body: { name: f.get("name"), remote_url: f.get("remote_url") } });
    $("#setMsg").textContent = "저장했어요.";
    setTimeout(() => { const m = $("#setMsg"); if (m) m.textContent = ""; }, 3000);
    tick();
  });
  $("#pcDel").addEventListener("click", async () => {
    if (!confirm(`'${pc.name}' PC 연결을 끊고 모든 렌더링 기록을 삭제할까요? 되돌릴 수 없어요.`)) return;
    await api(`/api/pcs/${pc.id}`, { method: "DELETE" });
    S.pcId = null; store.set("sid.pc", null); builtView = null; location.hash = "#/"; tick();
  });
  $("#mkCode").addEventListener("click", () => pairCode($("#pairBox"), pc.name));
}
function setSecurity() {
  $("#setBody").innerHTML = `<section class="panel setcard"><form class="pwbox" id="pwForm" autocomplete="on" style="margin:0;padding:0;border:0">
      <div class="pw-head"><h2>관리자 비밀번호</h2><span class="dim" id="pwInfo"></span></div>
      <input type="text" name="username" value="SID RenderFarm" autocomplete="username" hidden>
      <div class="pw-grid">
        <div class="field"><label for="pwCur">지금 비밀번호</label><input id="pwCur" type="password" autocomplete="current-password" required></div>
        <div class="field"><label for="pwNew">새 비밀번호 (8자 이상)</label><input id="pwNew" type="password" autocomplete="new-password" minlength="8" required></div>
        <div class="field"><label for="pwNew2">새 비밀번호 확인</label><input id="pwNew2" type="password" autocomplete="new-password" minlength="8" required></div>
        <button class="btn">${ic("check")}비밀번호 바꾸기</button>
      </div>
      <div class="err" id="pwMsg" role="alert"></div>
      <div class="faint" style="font-size:12px">바꾸면 이 기기를 빼고 다른 기기는 모두 로그아웃돼요. 5번 틀리면 10분 동안 로그인할 수 없어요.</div>
    </form></section>`;
  api("/api/settings").then((r) => { const el = $("#pwInfo"); if (el) el.textContent = r.password_changed ? `${stamp(r.password_changed)}에 바꿈` : "아직 처음 설정한 비밀번호를 쓰고 있어요"; }).catch(() => {});
  $("#pwForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#pwMsg");
    msg.style.color = "";
    if ($("#pwNew").value !== $("#pwNew2").value) { msg.textContent = "새 비밀번호 두 칸이 서로 달라요"; return; }
    const btn = $("#pwForm button");
    btn.disabled = true;
    try {
      await api("/api/settings/password", { method: "POST", body: { current: $("#pwCur").value, next: $("#pwNew").value } });
      e.target.reset();
      msg.style.color = "var(--done)";
      msg.textContent = "비밀번호를 바꿨어요. 다음 로그인부터 새 비밀번호를 쓰세요.";
      $("#pwInfo").textContent = "방금 바꿈";
    } catch (err) { if (err.message !== "login") msg.textContent = err.message; }
    btn.disabled = false;
  });
}
async function setNotify(pc) {
  const r = await api("/api/settings/notify");
  S.notify = r.notify;
  const n = r.notify, t = n.telegram;
  $("#setBody").innerHTML = `<section class="panel setcard">
      <div class="setcard-h"><h2>텔레그램 연동</h2><span id="tgState"></span></div>
      <ol class="steps dim"><li>텔레그램에서 <b>@BotFather</b>에게 <b>/newbot</b>을 보내 봇을 만들고, 받은 토큰을 아래에 넣어요.</li>
        <li>알림을 받을 채팅방(개인 대화나 단체방)에서 만든 봇에게 아무 메시지나 보내요. 단체방이면 봇을 초대해요.</li>
        <li>'Chat ID 찾기'를 누르고 채팅방을 고른 뒤 '테스트 보내기'로 확인하고 저장해요.</li></ol>
      <form id="tgForm" class="tg-grid" autocomplete="off">
        <div class="field"><label for="tgToken">봇 토큰</label><input id="tgToken" type="password" placeholder="${t.has_token ? `저장됨 ${esc(t.token_hint)} · 바꿀 때만 입력` : "123456789:ABC..."}" autocomplete="off"></div>
        <div class="field"><label for="tgChat">Chat ID</label><input id="tgChat" value="${esc(t.chat_id)}" placeholder="예: 123456789 또는 -100..."></div>
        <div class="tg-actions"><button type="button" class="btn ghost" id="tgFind">${ic("search")}Chat ID 찾기</button>
          <button type="button" class="btn ghost" id="tgTest">${ic("send")}테스트 보내기</button>
          <button class="btn">${ic("check")}저장</button></div>
      </form>
      <div id="tgChats" class="tg-chats"></div>
      <div class="err" id="tgMsg" role="status"></div>
      ${t.has_token ? `<button type="button" class="btn danger sm" id="tgClear">${ic("x")}텔레그램 연동 해제</button>` : ""}
    </section>
    <section class="panel setcard">
      <div class="setcard-h"><h2>받을 알림</h2><span class="dim" id="kindMsg"></span></div>
      <p class="dim" style="margin:0 0 6px">끈 알림도 이 대시보드의 이벤트에는 그대로 남아요. 텔레그램으로만 보내지 않아요.</p>
      <ul class="toggles">${KIND_INFO.map(([k, label, desc]) => `<li><label class="tgl"><span><b>${label}</b><small>${desc}</small></span>
          <input type="checkbox" role="switch" data-kind="${k}" ${n.kinds[k] !== false ? "checked" : ""}><i aria-hidden="true"></i></label>
          ${k === "progress" ? `<div class="seg sm" id="stepSeg" aria-label="진행률 알림 간격">${[[10, "10%마다"], [25, "25%마다"], [50, "50%마다"]].map(([v, l]) => `<button type="button" data-step="${v}" class="${n.progress_step === v ? "on" : ""}">${l}</button>`).join("")}</div>` : ""}</li>`).join("")}</ul>
      <div class="faint" id="applied" style="font-size:12px;margin-top:10px"></div>
    </section>`;
  const msg = (text, ok) => { const m = $("#tgMsg"); m.textContent = text; m.style.color = ok ? "var(--done)" : ""; };
  const tgState = () => { const s = S.notify.telegram; $("#tgState").innerHTML = s.has_token && s.chat_id ? `<span class="chip ok">${ic("check")}연결됨</span>` : `<span class="chip">연결 안 됨</span>`; };
  tgState();
  const val = () => ({ token: $("#tgToken").value.trim(), chat_id: $("#tgChat").value.trim() });
  $("#tgFind").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      const r = await api("/api/settings/notify/find-chat", { method: "POST", body: val() });
      if (!r.chats.length) msg("봇에게 온 메시지가 없어요. 텔레그램에서 봇에게 아무 메시지나 보낸 뒤 다시 눌러 주세요.");
      else { msg(""); $("#tgChats").innerHTML = `<span class="dim">채팅방을 고르세요</span>` + r.chats.map((c) => `<button type="button" class="btn ghost sm" data-chat="${esc(c.id)}">${esc(c.title || c.id)} <span class="faint num">${esc(c.id)}</span></button>`).join(""); }
    } catch (err) { if (err.message !== "login") msg(err.message); }
    e.target.disabled = false;
  });
  $("#tgChats").addEventListener("click", (e) => { const b = e.target.closest("[data-chat]"); if (b) { $("#tgChat").value = b.dataset.chat; $("#tgChats").innerHTML = ""; msg("Chat ID를 넣었어요. '테스트 보내기'로 확인하고 저장하세요.", true); } });
  $("#tgTest").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try { await api("/api/settings/notify/test", { method: "POST", body: val() }); msg("테스트 알림을 보냈어요. 텔레그램을 확인하세요.", true); }
    catch (err) { if (err.message !== "login") msg(err.message); }
    e.target.disabled = false;
  });
  $("#tgForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = val();
    if (!v.chat_id) { msg("Chat ID를 넣어 주세요."); return; }
    if (!v.token && !S.notify.telegram.has_token) { msg("봇 토큰을 넣어 주세요."); return; }
    try {
      const r = await api("/api/settings/notify", { method: "POST", body: v });
      S.notify = r.notify; $("#tgToken").value = ""; $("#tgToken").placeholder = `저장됨 ${r.notify.telegram.token_hint} · 바꿀 때만 입력`;
      tgState(); msg("저장했어요. PC 앱이 몇 초 안에 받아서 같은 채팅방으로 알림을 보내요.", true); notifyApplied(S.pc);
    } catch (err) { if (err.message !== "login") msg(err.message); }
  });
  $("#tgClear")?.addEventListener("click", async () => {
    if (!confirm("텔레그램 연동을 해제할까요? 더 이상 텔레그램으로 알림이 가지 않아요.")) return;
    const r = await api("/api/settings/notify", { method: "POST", body: { clear: true } });
    S.notify = r.notify; builtView = null; tick();
  });
  const saveKinds = async (extra = {}) => {
    const kinds = Object.fromEntries($$("[data-kind]").map((x) => [x.dataset.kind, x.checked]));
    try {
      const r = await api("/api/settings/notify", { method: "POST", body: { kinds, ...extra } });
      S.notify = r.notify; $("#kindMsg").textContent = "저장했어요"; notifyApplied(S.pc);
      setTimeout(() => { const k = $("#kindMsg"); if (k) k.textContent = ""; }, 2500);
    } catch (err) { if (err.message !== "login") alert(err.message); }
  };
  $$("[data-kind]").forEach((x) => x.addEventListener("change", () => saveKinds()));
  $$("[data-step]").forEach((b) => b.addEventListener("click", () => {
    $$("[data-step]").forEach((x) => x.classList.toggle("on", x === b));
    const pr = $('[data-kind="progress"]'); if (pr && !pr.checked) pr.checked = true;
    saveKinds({ progress_step: Number(b.dataset.step) });
  }));
}
function notifyApplied(pc) {  // PC 앱이 웹의 알림 설정을 받았는지
  const el = $("#applied");
  if (!el || !S.notify) return;
  const info = pc.info || {};
  if (!S.notify.v) { el.textContent = ""; return; }
  if (info.agent && isNewer("1.6.8", info.agent)) { el.innerHTML = `${ic("alert")} PC 앱을 v1.6.8 이상으로 업데이트해야 여기서 바꾼 알림이 적용돼요. (지금 v${esc(info.agent)})`; return; }
  el.innerHTML = String(info.notify_v) === String(S.notify.v) ? `<span class="ok-t">${ic("check")} PC에 적용됐어요</span>`
    : pc.online ? "PC가 몇 초 안에 받아서 적용해요." : "PC가 다시 연결되면 적용돼요.";
}

// ------------------------------------------------------------------ 렌더링 상세 (오른쪽 패널)
let drawerId = null;
async function drawer(id) {
  const d = await api(`/api/jobs/${encodeURIComponent(id)}`);
  const j = d.job, pc = d.pc || {};
  const nums = frameNumbers(j);
  const states = frameStates(j, nums.length);
  const thumbTs = new Map(d.thumbs);
  const timg = (n) => `/img/thumb:${j.id}:${n}?t=${thumbTs.get(n) || 0}`;
  const doneIdx = [...states].map((s, i) => (s === "D" ? i : -1)).filter((i) => i >= 0);
  const curIdx = states.indexOf("R");
  const p = pct(j), rem = jobRemaining(j);
  const secs = j.frame_secs || [];
  const lastSrc = d.last_ts ? `/img/last:${j.id}?t=${d.last_ts}` : null;
  const lastDone = thumbTs.size ? Math.max(...thumbTs.keys()) : (doneIdx.length ? nums[doneIdx[doneIdx.length - 1]] : null);
  const active = j.status === "active";
  const [rt, rc] = RESULT[j.result] || ["종료", ""];
  let nowP;
  if (active && pc.online === false) {
    nowP = `<div class="label">상태</div><div class="big bad">연결 끊김</div><div class="dim" style="font-size:13px">PC 마지막 신호 ${ago(pc.last_seen)}</div>`;
  } else if (active) {
    nowP = `<div class="label">지금 렌더링 중인 프레임</div><div class="big">${j.expected === 1 ? "STILL" : curIdx >= 0 ? nums[curIdx] : "—"}</div>
      <div class="dim" style="font-size:13px">${j.expected > 1 ? `${(j.done || 0) + 1}번째 / 총 ${j.expected}장` : "단일 이미지 렌더링"}</div>
      ${j.paused ? `<div class="alert" style="margin-top:12px">${ic("pause")}<span>원격으로 일시정지됨</span></div>` : j.warned ? `<div class="alert" style="margin-top:12px">${ic("alert")}<span>${warnText(j.warned)}</span></div>` : ""}
      ${diskAlert(j)}`;
  } else {
    nowP = `<div class="label">렌더링 결과</div><div class="big ${j.result === "ok" ? "done" : "bad"}" style="${j.result === "ok" ? "font-family:var(--ko);font-size:26px" : ""}">${rt}</div>
      <div class="dim" style="font-size:13px">${j.ended ? `${stamp(j.ended)} 종료` : ""}</div>
      ${j.result !== "ok" ? `<div class="alert ${rc === "error" ? "error" : ""}" style="margin-top:12px">${ic("alert")}<span>${esc(problemReason(d.events) || "아래 타임라인에서 자세한 내용을 확인하세요.")}</span></div>` : ""}`;
  }
  const avg = j.avg || (secs.length ? secs.reduce((a, b) => a + b, 0) / secs.length : 0);
  const stats = `<div class="label">진행률</div><div class="bigpct">${p ?? "—"}<span class="dim" style="font-size:18px">%</span></div>
    <dl class="kv" style="margin-top:14px">
      <dt>완료</dt><dd class="num">${j.done || 0} / ${j.expected ?? "?"}</dd>
      <dt>${active ? "경과" : "소요"}</dt><dd>${fmtDur((j.ended || now()) - j.started)}</dd>
      ${active && rem != null && j.expected > 1 && !j.warned ? `<dt>남은 시간</dt><dd>약 ${fmtDur(rem)}</dd><dt>예상 완료</dt><dd class="num">${clock(now() + rem)}</dd>` : ""}
      ${avg ? `<dt>프레임당 평균</dt><dd>${fmtDur(avg)}</dd>` : ""}
      <dt>시작</dt><dd class="num">${stamp(j.started)}</dd></dl>`;
  const recent = doneIdx.slice(-12).reverse().filter((i) => thumbTs.has(nums[i]));
  const many = nums.length > 400;
  const cells = nums.map((n, i) => {
    const s = states[i];
    const zoom = (s === "D" || s === "X") && thumbTs.has(n) ? ` data-zoom="${timg(n)}" data-cap="프레임 ${n}"` : "";
    return `<div class="f ${s}" title="프레임 ${n} ${STATE_NAME[s] || ""}${secs[i] ? `, ${fmtDur(secs[i])}` : ""}"${zoom}>${many ? "" : n}</div>`;
  }).join("");
  const count = (c) => [...states].filter((s) => s === c).length;
  return `<div class="dh"><div style="min-width:0"><h2>${esc(sceneName(j))}</h2>
      <div class="chips">${statusChip(j, pc.online !== false)}<span class="chip">${APP[j.app] || esc(j.app)}</span>${j.camera ? `<span class="chip">${ic("camera")}${esc(j.camera)}</span>` : ""}
        ${j.renderer ? `<span class="chip">${esc(j.renderer)}</span>` : ""}</div></div>
      <div class="ctl">${jobControls(j, pc)}${!active ? `<button class="btn ghost" onclick="window.print()">${ic("print")}리포트 인쇄</button>` : ""}
        <a class="btn ghost icon" href="${viewHash()}" aria-label="닫기">${ic("x")}</a></div></div>
    ${cmdStatus(d.commands, j.id)}
    <div class="hero3">
      <div class="panel">${nowP}</div>
      ${lastSrc ? `<div class="lastimg" data-zoom="${lastSrc}" data-cap="최근 완료 프레임 ${lastDone ?? ""}"><img src="${lastSrc}" alt="최근 완료 프레임"><span class="cap">최근 완료${lastDone != null && j.expected > 1 ? ` · 프레임 ${lastDone}` : ""}</span></div>`
        : `<div class="lastimg"><span class="dim">완료된 프레임 이미지가 아직 없어요</span></div>`}
      <div class="panel">${stats}</div>
    </div>
    <div class="dsec"><div class="bar ${barClass(j)}" style="height:8px"><i style="width:${p ?? 0}%"></i></div>
      <div class="legend"><span><i class="sw D"></i>완료 ${count("D")}</span>${active ? `<span><i class="sw R"></i>렌더링 중 ${count("R")}</span><span><i class="sw"></i>남음 ${count("Q")}</span>` : (count("N") ? `<span><i class="sw N"></i>렌더링 안 됨 ${count("N")}</span>` : "")}
        ${count("X") ? `<span><i class="sw X"></i>문제 ${count("X")}</span>` : ""}<span class="faint">렌더링 설정 ${esc(frameSpecText(j))}</span></div></div>
    ${recent.length ? `<div class="dsec"><h3>최근 완료 프레임</h3><div class="strip">${recent.map((i) => `<figure data-zoom="${timg(nums[i])}" data-cap="프레임 ${nums[i]}"><img src="${timg(nums[i])}" alt="" loading="lazy"><figcaption>${nums[i]}</figcaption></figure>`).join("")}</div></div>` : ""}
    ${nums.length > 1 ? `<div class="dsec"><h3>프레임 지도<span>완료된 칸을 누르면 이미지를 볼 수 있어요</span></h3>
      <div class="panel"><div class="grid ${many ? "tiny" : ""}" style="${many ? "--cell:12px;--cellh:12px" : ""}">${cells}</div></div></div>` : ""}
    <div class="dsec two">
      <div><h3>타임라인</h3><div class="panel">${timeline(d.events)}</div></div>
      <div><h3>${active ? "프레임별 렌더링 시간" : "작업 리포트"}</h3><div class="panel">${report(j, nums, secs, active)}</div></div>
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
      <dt>파일</dt><dd>${esc(j.scene || "-")}</dd>
      <dt>결과</dt><dd>${(RESULT[j.result] || ["-"])[0]}</dd>
      <dt>프레임</dt><dd class="num">${j.done || 0} / ${j.expected ?? "?"}</dd>
      <dt>시작</dt><dd class="num">${stamp(j.started)}</dd><dt>종료</dt><dd class="num">${j.ended ? stamp(j.ended) : "-"}</dd>
      <dt>총 소요</dt><dd>${fmtDur((j.ended || now()) - j.started)}</dd>
      ${vals.length ? `<dt>프레임 시간</dt><dd>평균 ${fmtDur(vals.reduce((a, b) => a + b, 0) / vals.length)}, 최소 ${fmtDur(Math.min(...vals))}, 최대 ${fmtDur(Math.max(...vals))}</dd>` : ""}
      <dt>저장 위치</dt><dd>${(j.outputs || []).map((o) => `<span class="pathline">${esc(dir(o))}${copyBtn(o)}</span>`).join("") || "저장 안 함"}</dd></dl>`;
  }
  if (vals.length > 1) {
    const W = 600, H = 150, max = Math.max(...vals), n = secs.length, bw = W / n;
    const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
    const bars = secs.map((s, i) => s > 0 ? `<rect x="${(i * bw).toFixed(2)}" y="${(H - s / max * (H - 10)).toFixed(1)}" width="${Math.max(1, bw - (n < 120 ? 1.5 : 0)).toFixed(2)}" height="${(s / max * (H - 10)).toFixed(1)}" rx="1" fill="${s > avg * 2 ? "#F5A524" : "#B5D334"}"><title>프레임 ${nums[i]}: ${fmtDur(s)}</title></rect>` : "").join("");
    const ay = (H - avg / max * (H - 10)).toFixed(1);
    h += `<div class="chart" style="margin-top:${active ? 0 : 16}px"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="프레임별 렌더링 시간">${bars}
      <line x1="0" x2="${W}" y1="${ay}" y2="${ay}" stroke="#ECE51C" stroke-dasharray="4 4" stroke-width="1"/></svg>
      <div class="legend"><span><i class="sw D"></i>프레임별 시간</span><span><i class="sw" style="background:var(--warn)"></i>평균의 2배 이상</span><span>점선은 평균 ${fmtDur(avg)}</span></div></div>`;
  } else if (active) {
    h += `<div class="empty-note">프레임이 2장 이상 끝나면 그래프가 나와요.</div>`;
  }
  return h;
}

// ------------------------------------------------------------------ 불러오는 동안 보여줄 자리 (빈 화면 대신)
const sk = (h, w = "100%", r = 10) => `<i class="sk" style="height:${h}px;width:${w};border-radius:${r}px"></i>`;
const SKEL_DRAWER = `<div class="skel" aria-busy="true" aria-label="불러오는 중" style="padding-top:24px">${sk(26, "45%")}${sk(18, "30%")}
  <div class="hero3" style="margin-top:20px">${sk(200, "100%", 16)}${sk(200, "100%", 16)}${sk(200, "100%", 16)}</div>${sk(8)}${sk(160, "100%", 16)}</div>`;

// ------------------------------------------------------------------ 갱신 루프 + 라우터
let timer = null;
function stopTimer() { clearTimeout(timer); timer = null; }
async function tick() {
  stopTimer();
  try {
    await dashboard();
    if (drawerId) put($("#drawerPanel"), await drawer(drawerId));
    document.body.classList.remove("locked");
    $("#logout").hidden = false;
  } catch (e) {
    if (e.message === "login") return;
    console.error(e);
    $("#synced").innerHTML = `<i class="dot err"></i>연결 오류: ${esc(e.message)}`;
  }
  timer = setTimeout(tick, document.hidden ? 30000 : 5000);
}
function route() {
  const h = location.hash || "";
  const m = h.match(/^#\/job\/([\w.\-]+)/);
  drawerId = m ? m[1] : null;
  if (!drawerId) {  // 렌더링 상세는 지금 페이지 위에 열린다
    const v = h.match(/^#\/(queue|events|settings)(?:\/(\w+))?/);
    const view = v ? v[1] : "home";
    const tab = v && v[1] === "settings" ? (v[2] || "general") : null;
    if (view !== S.view || tab !== S.tab) {
      S.view = view; S.tab = tab; builtView = null;
      if (view !== "home") { window.scrollTo({ top: 0 }); main.__h = null; main.innerHTML = SKEL_PAGE; main.setAttribute("aria-busy", "true"); }
      else if (!pendingScroll) window.scrollTo({ top: 0 });
    }
  }
  const dr = $("#drawer");
  if (drawerId) {
    if (dr.hidden) { $("#drawerPanel").__h = null; $("#drawerPanel").innerHTML = SKEL_DRAWER; }
    dr.hidden = false;
    document.body.style.overflow = "hidden";
  } else {
    dr.hidden = true;
    document.body.style.overflow = "";
  }
  tick();
}
function viewHash() { return S.view === "home" ? "#/" : `#/${S.view}${S.tab && S.tab !== "general" ? "/" + S.tab : ""}`; }
function closeDrawer() { location.hash = viewHash(); }
$("#drawer").addEventListener("click", (e) => { if (e.target.id === "drawer") closeDrawer(); });
window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
route();
