// 3dworks — SID Render Monitor 웹 대시보드 + 에이전트 API (Cloudflare Worker)
// 시각은 모두 초 단위(유닉스 타임). 이미지는 D1 images 테이블에 저장(R2 활성화 후 이전 예정).

const JSON_HDR = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" };
const J = (data, status = 200, headers = {}) =>
  new Response(JSON.stringify(data), { status, headers: { ...JSON_HDR, ...headers } });
const nowS = () => Math.floor(Date.now() / 1000);
const hex = (buf) => [...new Uint8Array(buf)].map((x) => x.toString(16).padStart(2, "0")).join("");
const rand = (n = 24) => { const a = new Uint8Array(n); crypto.getRandomValues(a); return hex(a); };
const sha256 = async (s) => hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)));
const MAX_IMAGE = 1_900_000;
const ACTIONS = { stop: "렌더링 종료", pause: "일시정지", resume: "재개", start: "열린 씬 렌더링 시작",
  continue: "이어서 렌더링", rerender: "다시 렌더링",
  queue_pause: "대기열 일시정지", queue_resume: "대기열 다시 시작", queue_move: "대기열 순서 변경",
  sysinfo: "시스템 정보 새로고침" };
const QUIET = new Set(["queue_move", "sysinfo"]);  // 이벤트 기록을 남기지 않는 가벼운 명령
const CMD_TTL = 120;  // 2분 안에 PC가 받지 않으면 무효
const ONLINE_SEC = 90;

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const p = url.pathname;
    try {
      if (p.startsWith("/api/agent/")) return await agentApi(req, env, url);
      if (p === "/api/login" && req.method === "POST") return await login(req, env);
      if (p === "/api/logout") return await logout(req, env);
      if (p.startsWith("/api/") || p.startsWith("/img/")) {
        if (!(await authed(req, env))) return J({ error: "login" }, 401);
        if (p.startsWith("/img/")) return await getImage(env, decodeURIComponent(p.slice(5)));
        return await webApi(req, env, url);
      }
      return env.ASSETS.fetch(req);
    } catch (e) {
      console.error(e);
      return J({ error: String(e && e.message || e) }, 500);
    }
  },
  async scheduled(ev, env) {
    await checkOffline(env);
    if (new Date(ev.scheduledTime).getUTCMinutes() < 5) await cleanup(env);
  },
};

// ------------------------------------------------------------------ 로그인 (관리자 비밀번호 1개)
function cookie(req, name) {
  const m = (req.headers.get("cookie") || "").match(new RegExp("(?:^|; )" + name + "=([^;]+)"));
  return m ? m[1] : null;
}

// 관리자 비밀번호: 웹에서 바꾸면 D1 settings 에 PBKDF2 해시로 저장되고, 시크릿(ADMIN_PASSWORD)보다 우선한다
async function getSetting(env, key) {
  const r = await env.DB.prepare("SELECT value FROM settings WHERE key = ?").bind(key).first();
  return r ? JSON.parse(r.value) : null;
}
function setSetting(env, key, value) {
  return env.DB.prepare("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
    .bind(key, JSON.stringify(value));
}
async function pbkdf2(pw, saltHex, iter) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveBits"]);
  const salt = new Uint8Array(saltHex.match(/../g).map((h) => parseInt(h, 16)));
  return hex(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, key, 256));
}
function sameStr(a, b) {  // 길이 같은 문자열을 시간 차이 없이 비교
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}
async function checkPassword(env, pw) {
  pw = String(pw || "");
  const st = await getSetting(env, "admin_pw");
  if (st) return sameStr(await pbkdf2(pw, st.salt, st.iter), st.hash);
  if (!env.ADMIN_PASSWORD) return null;  // 아직 아무 비밀번호도 없음
  return sameStr(await sha256(pw), await sha256(env.ADMIN_PASSWORD));
}

async function login(req, env) {
  const { password } = await req.json().catch(() => ({}));
  const t = nowS();
  const failKey = "login_fail:" + (req.headers.get("cf-connecting-ip") || "local");  // 접속 주소별로 따로 센다
  const fail = (await getSetting(env, failKey)) || { n: 0, since: t };
  if (fail.n >= 5 && t - fail.since < 600) return J({ error: "비밀번호를 여러 번 틀려서 10분 동안 로그인할 수 없어요" }, 429);
  const ok = await checkPassword(env, password);
  if (ok === null) return J({ error: "관리자 비밀번호가 아직 없어요. Cloudflare에서 ADMIN_PASSWORD 시크릿을 먼저 설정해 주세요" }, 500);
  if (!ok) {
    const f = t - fail.since < 600 ? { n: fail.n + 1, since: fail.since } : { n: 1, since: t };
    await setSetting(env, failKey, f).run();
    if (f.n >= 5) return J({ error: "비밀번호를 여러 번 틀려서 10분 동안 로그인할 수 없어요" }, 429);
    return J({ error: "비밀번호가 맞지 않아요" }, 401);
  }
  const token = rand(32);
  const exp = t + 30 * 86400;
  await env.DB.batch([
    env.DB.prepare("INSERT INTO sessions (token, expires) VALUES (?, ?)").bind(token, exp),
    env.DB.prepare("DELETE FROM settings WHERE key = ?").bind(failKey),
  ]);
  return J({ ok: true }, 200, {
    "set-cookie": `sid3d=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${30 * 86400}`,
  });
}

async function logout(req, env) {
  const t = cookie(req, "sid3d");
  if (t) await env.DB.prepare("DELETE FROM sessions WHERE token = ?").bind(t).run();
  return J({ ok: true }, 200, { "set-cookie": "sid3d=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0" });
}

async function changePassword(req, env) {
  const b = await req.json().catch(() => ({}));
  const next = String(b.next || "");
  if (!(await checkPassword(env, b.current))) return J({ error: "지금 비밀번호가 맞지 않아요" }, 400);
  if (next.length < 8) return J({ error: "새 비밀번호는 8자 이상이어야 해요" }, 400);
  if (next === String(b.current || "")) return J({ error: "지금 비밀번호와 다른 비밀번호를 입력해 주세요" }, 400);
  const salt = rand(16), iter = 100000;
  const keep = cookie(req, "sid3d");
  await env.DB.batch([
    setSetting(env, "admin_pw", { salt, iter, hash: await pbkdf2(next, salt, iter), changed: nowS() }),
    env.DB.prepare("DELETE FROM sessions WHERE token != ?").bind(keep || ""),  // 다른 기기는 모두 로그아웃
  ]);
  return J({ ok: true });
}

async function authed(req, env) {
  const t = cookie(req, "sid3d");
  if (!t) return false;
  const row = await env.DB.prepare("SELECT expires FROM sessions WHERE token = ?").bind(t).first();
  return !!row && row.expires > nowS();
}

// ------------------------------------------------------------------ 에이전트 API
async function agentPc(req, env) {
  const m = (req.headers.get("authorization") || "").match(/^Bearer (.+)$/);
  if (!m) return null;
  return env.DB.prepare("SELECT * FROM pcs WHERE token_hash = ?").bind(await sha256(m[1])).first();
}

async function agentApi(req, env, url) {
  const p = url.pathname;

  if (p === "/api/agent/pair" && req.method === "POST") {
    const { code, hostname } = await req.json();
    const row = await env.DB.prepare("SELECT * FROM pair_codes WHERE code = ? AND pc_id IS NULL AND expires > ?")
      .bind(String(code || "").trim(), nowS()).first();
    if (!row) return J({ error: "연결 코드가 틀렸거나 만료됐어요 (10분 유효)" }, 400);
    const id = "pc" + rand(4);
    const token = rand(32);
    await env.DB.batch([
      env.DB.prepare("INSERT INTO pcs (id, name, token_hash, created, info) VALUES (?, ?, ?, ?, ?)")
        .bind(id, row.name || hostname || id, await sha256(token), nowS(), JSON.stringify({ hostname })),
      env.DB.prepare("UPDATE pair_codes SET pc_id = ? WHERE code = ?").bind(id, row.code),
    ]);
    return J({ pc_id: id, token, name: row.name });
  }

  const pc = await agentPc(req, env);
  if (!pc) return J({ error: "unauthorized" }, 401);

  if (p === "/api/agent/poll" && req.method === "GET") {
    // 몇 초마다 호출: 명령이 있을 때만 DB에 쓴다
    const t = nowS();
    const rows = (await env.DB.prepare(
      "SELECT id, job_id, action, args FROM commands WHERE pc_id = ? AND status = 'pending' AND expires > ? ORDER BY id")
      .bind(pc.id, t).all()).results;
    if (rows.length) {
      await env.DB.batch(rows.map((r) => env.DB.prepare("UPDATE commands SET status = 'sent' WHERE id = ?").bind(r.id)));
    }
    const pre = `${pc.id}.`;
    const out = { commands: rows.map((r) => ({ id: r.id, action: r.action, args: parse(r.args, {}),
      job: r.job_id && r.job_id.startsWith(pre) ? r.job_id.slice(pre.length) : null })) };
    // 웹에서 바꾼 알림 설정: PC가 가진 버전(nv)과 다를 때만 보냄
    const n = await getSetting(env, "notify");
    if (n && String(n.v) !== String(url.searchParams.get("nv") || "")) out.notify = n;
    return J(out);
  }

  if (p === "/api/agent/sync" && req.method === "POST") {
    const body = await req.json();
    const t = nowS();
    const stmts = [];
    for (const r of body.cmd_results || []) {
      const cmd = await env.DB.prepare("SELECT * FROM commands WHERE id = ? AND pc_id = ?").bind(r.id, pc.id).first();
      if (!cmd) continue;
      const ex = String(r.message || "").match(/^EXISTS:(\d+):(.*)$/);
      if (ex) {  // 출력 폴더에 기존 파일이 있음 → 웹에서 덮어쓰기/백업/이어서/취소 선택
        stmts.push(env.DB.prepare("UPDATE commands SET status = 'needs_choice', result = ?, done_at = ? WHERE id = ?")
          .bind(JSON.stringify({ count: Number(ex[1]), dir: ex[2] }), t, cmd.id));
        continue;
      }
      stmts.push(env.DB.prepare("UPDATE commands SET status = ?, result = ?, done_at = ? WHERE id = ?")
        .bind(r.ok ? "done" : "failed", String(r.message || ""), t, cmd.id));
      if (!QUIET.has(cmd.action) || !r.ok) stmts.push(env.DB.prepare("INSERT INTO events (pc_id, job_id, ts, level, kind, title, body) VALUES (?, ?, ?, ?, 'command', ?, ?)")
        .bind(pc.id, cmd.job_id, t, r.ok ? "ok" : "error",
          `${r.ok ? "✅" : "❌"} 원격 ${ACTIONS[cmd.action] || cmd.action} ${r.ok ? "완료" : "실패"}`, String(r.message || "")));
    }
    if (pc.offline_alerted) {  // 끊김 알림 뒤 다시 연결됨
      const msg = `🔌 PC 다시 연결됨 · ${pc.name}\n${fmtDur(t - (pc.last_seen || t))} 동안 신호가 없었어요.`;
      stmts.push(env.DB.prepare("UPDATE pcs SET offline_alerted = NULL WHERE id = ?").bind(pc.id));
      stmts.push(env.DB.prepare("INSERT INTO events (pc_id, ts, level, kind, title, body) VALUES (?, ?, 'ok', 'online', ?, ?)")
        .bind(pc.id, t, `🔌 PC 다시 연결됨 · ${pc.name}`, msg.split("\n").slice(1).join("\n")));
      await telegram(env, msg, "offline");
    }
    if (body.info) {
      stmts.push(env.DB.prepare("UPDATE pcs SET last_seen = ?, info = ? WHERE id = ?")
        .bind(t, JSON.stringify(body.info), pc.id));
    } else {
      stmts.push(env.DB.prepare("UPDATE pcs SET last_seen = ? WHERE id = ?").bind(t, pc.id));
    }
    if (body.queue) {  // 렌더링 대기열 요약 (바뀔 때만 옴)
      stmts.push(env.DB.prepare("UPDATE pcs SET queue = ?, queue_ts = ? WHERE id = ?")
        .bind(JSON.stringify(body.queue).slice(0, 200000), t, pc.id));
    }
    for (const j of body.jobs || []) stmts.push(upsertJob(env, pc.id, j, t));
    for (const e of body.events || []) {
      stmts.push(env.DB.prepare(
        "INSERT INTO events (pc_id, job_id, ts, level, kind, title, body) VALUES (?, ?, ?, ?, ?, ?, ?)")
        .bind(pc.id, e.job ? `${pc.id}.${e.job}` : null, e.ts || t, e.level || "info", e.kind || null,
          e.title || "", e.body || ""));
    }
    await env.DB.batch(stmts);
    return J({ ok: true, name: pc.name });
  }

  if (p === "/api/agent/image" && req.method === "PUT") {
    const key = url.searchParams.get("key") || "";
    let full;
    if (key === "shot") full = `shot:${pc.id}`;
    else if (/^(thumb|last):[\w.\-]+(:-?\d+)?$/.test(key)) {
      const [kind, job, frame] = key.split(":");
      full = `${kind}:${pc.id}.${job}` + (frame !== undefined ? `:${frame}` : "");
    } else return J({ error: "bad key" }, 400);
    const data = await req.arrayBuffer();
    if (data.byteLength > MAX_IMAGE) return J({ error: "too large" }, 413);
    const t = nowS();
    const stmts = [env.DB.prepare(
      "INSERT INTO images (key, data, mime, ts) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET data = excluded.data, mime = excluded.mime, ts = excluded.ts")
      .bind(full, data, req.headers.get("content-type") || "image/jpeg", t)];
    if (key === "shot") stmts.push(env.DB.prepare("UPDATE pcs SET shot_ts = ?, last_seen = ? WHERE id = ?").bind(t, t, pc.id));
    await env.DB.batch(stmts);
    return J({ ok: true });
  }

  return J({ error: "not found" }, 404);
}

function upsertJob(env, pcId, j, t) {
  const s = (v) => (v === undefined || v === null ? null : typeof v === "string" ? v : JSON.stringify(v));
  const cols = ["id", "pc_id", "app", "scene", "renderer", "status", "result", "expected", "done", "frames", "states",
    "frame_secs", "outputs", "items", "started", "ended", "updated", "warned", "avg", "eta", "stage", "paused", "camera", "disk"];
  const vals = [`${pcId}.${j.id}`, pcId, j.app, j.scene, j.renderer, j.status, j.result ?? null,
    j.expected ?? null, j.done ?? 0, s(j.frames), j.states ?? null, s(j.frame_secs), s(j.outputs), s(j.items),
    j.started ?? null, j.ended ?? null, t, j.warned ?? null, j.avg ?? null, j.eta ?? null, s(j.stage), j.paused ? 1 : 0, j.camera || null, s(j.disk)];
  const upd = cols.slice(2).map((c) => `${c} = excluded.${c}`).join(", ");
  return env.DB.prepare(
    `INSERT INTO jobs (${cols.join(", ")}) VALUES (${cols.map(() => "?").join(", ")}) ON CONFLICT(id) DO UPDATE SET ${upd}`)
    .bind(...vals);
}

// ------------------------------------------------------------------ 웹 API
const parse = (v, d = null) => { try { return v ? JSON.parse(v) : d; } catch { return d; } };

function pcOut(pc) {
  return {
    id: pc.id, name: pc.name, created: pc.created, last_seen: pc.last_seen, remote_url: pc.remote_url,
    shot_ts: pc.shot_ts, info: parse(pc.info, {}), queue: parse(pc.queue), queue_ts: pc.queue_ts, online: !!pc.last_seen && nowS() - pc.last_seen < ONLINE_SEC,
  };
}

function jobOut(j, full = false) {
  const o = {
    id: j.id, pc_id: j.pc_id, app: j.app, scene: j.scene, renderer: j.renderer, status: j.status, result: j.result,
    expected: j.expected, done: j.done, started: j.started, ended: j.ended, updated: j.updated, warned: j.warned,
    avg: j.avg, eta: j.eta, stage: parse(j.stage), outputs: parse(j.outputs, []), items: parse(j.items, []),
    paused: !!j.paused, camera: j.camera || null, disk: parse(j.disk),
  };
  if (full) Object.assign(o, { frames: parse(j.frames), states: j.states || "", frame_secs: parse(j.frame_secs, []) });
  return o;
}

const SUMMARY_COLS = "id, pc_id, app, scene, renderer, status, result, expected, done, started, ended, updated, warned, avg, eta, stage, outputs, items, paused, camera, disk";

async function webApi(req, env, url) {
  const p = url.pathname;
  const m = req.method;
  const DB = env.DB;

  if (p === "/api/settings" && m === "GET") {
    const st = await getSetting(env, "admin_pw");
    return J({ now: nowS(), password_changed: st ? st.changed : null });
  }
  if (p === "/api/settings/password" && m === "POST") return await changePassword(req, env);
  if (p === "/api/settings/notify" && m === "GET") return J({ now: nowS(), notify: notifyOut(await getNotify(env)) });
  if (p === "/api/settings/notify" && m === "POST") {
    const b = await req.json().catch(() => ({}));
    const cur = await getNotify(env);
    const next = {
      telegram: {
        // 토큰 칸을 비워 두면 저장된 토큰을 그대로 둔다 (화면에는 끝 4자리만 보여줌). clear: true 면 연동 해제
        token: b.clear ? "" : (typeof b.token === "string" && b.token.trim() ? b.token.trim() : cur.telegram.token),
        chat_id: b.clear ? "" : String(b.chat_id ?? cur.telegram.chat_id ?? "").trim(),
      },
      kinds: { ...cur.kinds, ...(b.kinds || {}) },
      progress_step: [0, 10, 25, 50].includes(Number(b.progress_step)) ? Number(b.progress_step) : cur.progress_step,
      url: url.origin,  // 알림 속 대시보드 링크
      v: nowS(),
    };
    await setSetting(env, "notify", next).run();
    return J({ ok: true, notify: notifyOut(next) });
  }
  if (p === "/api/settings/notify/test" && m === "POST") {
    const b = await req.json().catch(() => ({}));
    const n = await getNotify(env);
    const token = (b.token || "").trim() || n.telegram.token, chat = String(b.chat_id || n.telegram.chat_id || "").trim();
    if (!token || !chat) return J({ error: "봇 토큰과 Chat ID를 먼저 입력해 주세요" }, 400);
    const r = await tg(token, "sendMessage", { chat_id: chat, text: "✅ SID RenderFarm 테스트 알림이에요. 이 채팅방으로 렌더링 알림이 와요." });
    return r.ok ? J({ ok: true }) : J({ error: tgError(r) }, 400);
  }
  if (p === "/api/settings/notify/find-chat" && m === "POST") {
    const b = await req.json().catch(() => ({}));
    const token = (b.token || "").trim() || (await getNotify(env)).telegram.token;
    if (!token) return J({ error: "봇 토큰을 먼저 입력해 주세요" }, 400);
    const r = await tg(token, "getUpdates", { limit: 50 });
    if (!r.ok) return J({ error: tgError(r) }, 400);
    const chats = new Map();
    for (const u of r.result || []) {
      const c = (u.message || u.channel_post || u.my_chat_member || {}).chat;
      if (c) chats.set(String(c.id), { id: String(c.id), title: c.title || [c.first_name, c.last_name].filter(Boolean).join(" ") || c.username || "", type: c.type });
    }
    return J({ chats: [...chats.values()] });
  }

  if (p === "/api/overview" && m === "GET") {
    const pcs = (await DB.prepare("SELECT * FROM pcs ORDER BY created").all()).results;
    const active = (await DB.prepare(`SELECT ${SUMMARY_COLS} FROM jobs WHERE status = 'active' ORDER BY started DESC`).all()).results;
    const recent = (await DB.prepare(`SELECT ${SUMMARY_COLS} FROM jobs WHERE status != 'active' ORDER BY ended DESC LIMIT 40`).all()).results;
    const events = (await DB.prepare("SELECT * FROM events ORDER BY ts DESC LIMIT 30").all()).results;
    const since = nowS() - 86400;
    const probs = (await DB.prepare("SELECT pc_id, COUNT(*) AS n FROM events WHERE ts > ? AND level IN ('warn','error') GROUP BY pc_id").bind(since).all()).results;
    const out = pcs.map((pc) => {
      const o = pcOut(pc);
      o.active = active.filter((j) => j.pc_id === pc.id).map((j) => jobOut(j));
      const last = recent.find((j) => j.pc_id === pc.id);
      o.last = last ? jobOut(last) : null;
      o.problems24h = (probs.find((x) => x.pc_id === pc.id) || {}).n || 0;
      return o;
    });
    return J({ now: nowS(), pcs: out, events });
  }

  if (p === "/api/pcs/pair" && m === "POST") {
    const { name } = await req.json().catch(() => ({}));
    let code;
    for (let i = 0; i < 5; i++) {
      code = String(100000 + (crypto.getRandomValues(new Uint32Array(1))[0] % 900000));
      const used = await DB.prepare("SELECT 1 FROM pair_codes WHERE code = ?").bind(code).first();
      if (!used) break;
    }
    const expires = nowS() + 600;
    await DB.prepare("INSERT OR REPLACE INTO pair_codes (code, name, expires) VALUES (?, ?, ?)")
      .bind(code, String(name || "").trim() || "새 PC", expires).run();
    return J({ code, expires });
  }

  if (p === "/api/events" && m === "GET") {  // 이벤트 기록 (대시보드 8개씩, 이벤트 페이지는 per·종류·검색)
    const pcId = url.searchParams.get("pc");
    const page = Math.max(0, Number(url.searchParams.get("page") || 0));
    const per = Math.min(100, Math.max(1, Number(url.searchParams.get("per") || 8)));
    const conds = [], args = [];
    if (pcId) { conds.push("e.pc_id = ?"); args.push(pcId); }
    const g = url.searchParams.get("group");
    if (g === "problem") conds.push("e.level IN ('warn','error')");
    else if (g === "done") conds.push("(e.kind = 'ok' OR (e.level = 'ok' AND e.kind NOT IN ('command','online')))");
    else if (g === "start") conds.push("e.kind IN ('start','resume')");
    else if (g === "remote") conds.push("e.kind = 'command'");
    else if (g === "system") conds.push("e.kind IN ('offline','online','update','disk','queue')");
    const q = String(url.searchParams.get("q") || "").trim();
    if (q) { conds.push("(e.title LIKE ? OR e.body LIKE ? OR j.scene LIKE ?)"); args.push(`%${q}%`, `%${q}%`, `%${q}%`); }
    const since = Number(url.searchParams.get("since") || 0);
    if (since) { conds.push("e.ts >= ?"); args.push(since); }
    const where = conds.length ? "WHERE " + conds.join(" AND ") : "";
    const from = "FROM events e LEFT JOIN jobs j ON j.id = e.job_id";
    const total = (await DB.prepare(`SELECT COUNT(*) AS n ${from} ${where}`).bind(...args).first()).n;
    const events = (await DB.prepare(`SELECT e.*, j.scene AS job_scene, j.camera AS job_camera, j.app AS job_app ${from} ${where} ORDER BY e.ts DESC LIMIT ? OFFSET ?`)
      .bind(...args, per, page * per).all()).results;
    return J({ now: nowS(), events, total, page, per });
  }

  const pjM = p.match(/^\/api\/pcs\/([\w]+)\/jobs$/);
  if (pjM && m === "GET") {  // 렌더링 기록 페이지 (8개씩)
    const page = Math.max(0, Number(url.searchParams.get("page") || 0));
    const per = Math.min(200, Math.max(1, Number(url.searchParams.get("per") || 8)));  // 내보내기는 한 번에 많이
    let where = "pc_id = ?";
    const args = [pjM[1]];
    const q = String(url.searchParams.get("q") || "").trim();
    if (q) { where += " AND (scene LIKE ? OR camera LIKE ?)"; args.push(`%${q}%`, `%${q}%`); }
    const f = url.searchParams.get("filter");  // ok | problem | active
    if (f === "ok") where += " AND status != 'active' AND result = 'ok'";
    else if (f === "problem") where += " AND status != 'active' AND result IN ('error','crash','partial','unknown')";
    else if (f === "active") where += " AND status = 'active'";
    const since = Number(url.searchParams.get("since") || 0);
    if (since) { where += " AND started >= ?"; args.push(since); }
    const total = (await DB.prepare(`SELECT COUNT(*) AS n FROM jobs WHERE ${where}`).bind(...args).first()).n;
    const jobs = (await DB.prepare(`SELECT ${SUMMARY_COLS} FROM jobs WHERE ${where} ORDER BY started DESC LIMIT ? OFFSET ?`)
      .bind(...args, per, page * per).all()).results;
    return J({ now: nowS(), jobs: jobs.map((j) => jobOut(j)), total, page, per });
  }

  const ccM = p.match(/^\/api\/commands\/(\d+)\/cancel$/);
  if (ccM && m === "POST") {
    await DB.prepare("UPDATE commands SET status = 'cancelled', done_at = ? WHERE id = ? AND status = 'needs_choice'")
      .bind(nowS(), Number(ccM[1])).run();
    return J({ ok: true });
  }

  const cmdM = p.match(/^\/api\/pcs\/([\w]+)\/commands$/);
  if (cmdM && m === "POST") {
    const id = cmdM[1];
    const pc = await DB.prepare("SELECT * FROM pcs WHERE id = ?").bind(id).first();
    if (!pc) return J({ error: "PC를 찾을 수 없어요" }, 404);
    if (!pcOut(pc).online) return J({ error: "PC가 오프라인이라 명령을 보낼 수 없어요" }, 409);
    const b = await req.json().catch(() => ({}));
    if (!ACTIONS[b.action]) return J({ error: "알 수 없는 명령" }, 400);
    const jobId = b.job_id ? String(b.job_id) : null;
    if (jobId && !jobId.startsWith(`${id}.`)) return J({ error: "잘못된 렌더링 ID" }, 400);
    const t = nowS();
    const dup = QUIET.has(b.action) ? null : await DB.prepare("SELECT id FROM commands WHERE pc_id = ? AND action = ? AND status IN ('pending','sent') AND expires > ?")
      .bind(id, b.action, t).first();
    if (dup) return J({ ok: true, id: dup.id, duplicate: true });
    const r = await DB.prepare("INSERT INTO commands (pc_id, job_id, action, args, created, expires) VALUES (?, ?, ?, ?, ?, ?)")
      .bind(id, jobId, b.action, JSON.stringify(b.args || {}), t, t + CMD_TTL).run();
    if (!QUIET.has(b.action)) {
      await DB.prepare("INSERT INTO events (pc_id, job_id, ts, level, kind, title, body) VALUES (?, ?, ?, 'info', 'command', ?, ?)")
        .bind(id, jobId, t, `🕹️ 원격 ${ACTIONS[b.action]} 요청`, "웹 대시보드에서 요청").run();
    }
    return J({ ok: true, id: r.meta.last_row_id });
  }

  const pcM = p.match(/^\/api\/pcs\/([\w]+)$/);
  if (pcM) {
    const id = pcM[1];
    const pc = await DB.prepare("SELECT * FROM pcs WHERE id = ?").bind(id).first();
    if (!pc) return J({ error: "PC를 찾을 수 없어요" }, 404);
    if (m === "GET") {
      const jobs = (await DB.prepare(`SELECT ${SUMMARY_COLS} FROM jobs WHERE pc_id = ? ORDER BY started DESC LIMIT 50`).bind(id).all()).results;
      const events = (await DB.prepare("SELECT * FROM events WHERE pc_id = ? ORDER BY ts DESC LIMIT 100").bind(id).all()).results;
      const commands = await recentCommands(DB, id);
      return J({ now: nowS(), pc: pcOut(pc), jobs: jobs.map((j) => jobOut(j)), events, commands,
        stats: await dayStats(DB, id, Number(url.searchParams.get("since") || 0) || nowS() - 86400,
          Math.min(31, Math.max(1, Number(url.searchParams.get("days") || 1)))) });
    }
    if (m === "PATCH") {
      const b = await req.json();
      await DB.prepare("UPDATE pcs SET name = COALESCE(?, name), remote_url = ? WHERE id = ?")
        .bind(b.name ? String(b.name).trim() : null, b.remote_url ? String(b.remote_url).trim() : null, id).run();
      return J({ ok: true });
    }
    if (m === "DELETE") {
      await DB.batch([
        DB.prepare("DELETE FROM images WHERE key = ? OR key LIKE ? OR key LIKE ?").bind(`shot:${id}`, `thumb:${id}.%`, `last:${id}.%`),
        DB.prepare("DELETE FROM events WHERE pc_id = ?").bind(id),
        DB.prepare("DELETE FROM jobs WHERE pc_id = ?").bind(id),
        DB.prepare("DELETE FROM pcs WHERE id = ?").bind(id),
      ]);
      return J({ ok: true });
    }
  }

  const jobM = p.match(/^\/api\/jobs\/([\w.\-]+)$/);
  if (jobM && m === "GET") {
    const j = await DB.prepare("SELECT * FROM jobs WHERE id = ?").bind(jobM[1]).first();
    if (!j) return J({ error: "렌더링 기록을 찾을 수 없어요" }, 404);
    const pc = await DB.prepare("SELECT * FROM pcs WHERE id = ?").bind(j.pc_id).first();
    const events = (await DB.prepare("SELECT * FROM events WHERE job_id = ? ORDER BY ts").bind(j.id).all()).results;
    const thumbs = (await DB.prepare("SELECT key, ts FROM images WHERE key LIKE ?").bind(`thumb:${j.id}:%`).all()).results
      .map((r) => [Number(r.key.split(":").pop()), r.ts]);
    const last = await DB.prepare("SELECT ts FROM images WHERE key = ?").bind(`last:${j.id}`).first();
    const commands = await recentCommands(DB, j.pc_id);
    return J({ now: nowS(), job: jobOut(j, true), pc: pc ? pcOut(pc) : null, events, thumbs, last_ts: last ? last.ts : null, commands });
  }

  return J({ error: "not found" }, 404);
}

async function recentCommands(DB, pcId) {
  const t = nowS();
  await DB.prepare("UPDATE commands SET status = 'expired' WHERE pc_id = ? AND status IN ('pending','sent') AND expires < ?")
    .bind(pcId, t - 60).run();
  return (await DB.prepare("SELECT id, pc_id, job_id, action, status, result, created, done_at FROM commands WHERE pc_id = ? ORDER BY id DESC LIMIT 5")
    .bind(pcId).all()).results.map((c) => ({ ...c, label: ACTIONS[c.action] || c.action }));
}

async function getImage(env, key) {
  const row = await env.DB.prepare("SELECT data, mime, ts FROM images WHERE key = ?").bind(key).first();
  if (!row) return new Response("not found", { status: 404 });
  const cache = key.startsWith("thumb:") ? "private, max-age=86400" : "private, max-age=30";
  // D1은 BLOB을 숫자 배열로 돌려준다
  const body = row.data instanceof ArrayBuffer ? row.data : new Uint8Array(row.data);
  return new Response(body, { headers: { "content-type": row.mime, "cache-control": cache } });
}

// ------------------------------------------------------------------ PC 연결 끊김 감지 (5분마다)
// PC가 꺼지거나 먹통이면 에이전트가 알림을 보낼 수 없으니 서버가 대신 보낸다.
const OFFLINE_AFTER = 180;

function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  return h ? `${h}시간 ${m}분` : m ? `${m}분` : `${sec}초`;
}

// 하루 통계 (since = 브라우저 기준 오늘 0시). 전날 같은 구간과 비교값도 함께
async function dayStats(DB, id, since, days = 1) {
  const t = nowS();
  const one = async (a, b) => {
    const done = (await DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE pc_id = ? AND status != 'active' AND result = 'ok' AND ended >= ? AND ended < ?")
      .bind(id, a, b).first()).n;
    const secs = (await DB.prepare(`SELECT COALESCE(SUM(MIN(COALESCE(ended, ?), ?) - MAX(started, ?)), 0) AS s FROM jobs
      WHERE pc_id = ? AND started < ? AND COALESCE(ended, ?) > ?`).bind(t, b, a, id, b, t, a).first()).s;
    const problems = (await DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE pc_id = ? AND status != 'active' AND result IN ('error','crash','partial') AND ended >= ? AND ended < ?")
      .bind(id, a, b).first()).n;
    return { done, secs: Math.max(0, secs || 0), problems };
  };
  const today = await one(since, t + 1);
  const yday = await one(since - days * 86400, since);  // 바로 앞의 같은 길이 기간
  return { since, ...today, yday };
}

// ------------------------------------------------------------------ 알림 설정 (웹 설정 > 알림)
// 웹에서 저장한 텔레그램 연동·알림 종류는 D1 settings.notify 에 있고, PC 앱이 poll 로 받아 같은 설정으로 보낸다.
const NOTIFY_KINDS = ["start", "progress", "done", "problem", "user_stop", "stall", "disk", "queue", "offline", "update", "command"];
async function getNotify(env) {
  const n = (await getSetting(env, "notify")) || {};
  const kinds = Object.fromEntries(NOTIFY_KINDS.map((k) => [k, true]));
  kinds.command = false;  // 원격 명령 결과는 기본으로 끔 (웹에서 직접 누른 것이라)
  return {
    telegram: { token: env.TELEGRAM_BOT_TOKEN || "", chat_id: env.TELEGRAM_CHAT_ID || "", ...(n.telegram || {}) },
    kinds: { ...kinds, ...(n.kinds || {}) }, progress_step: n.progress_step ?? 25, v: n.v || null,
    url: env.PUBLIC_URL || n.url || "",
  };
}
function notifyOut(n) {  // 화면에는 토큰 끝 4자리만
  const t = n.telegram.token || "";
  return { telegram: { has_token: !!t, token_hint: t ? `••••${t.slice(-4)}` : "", chat_id: n.telegram.chat_id || "" },
    kinds: n.kinds, progress_step: n.progress_step, v: n.v };
}
async function tg(token, method, body) {
  try {
    const r = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { return { ok: false, description: String(e) }; }
}
function tgError(r) {
  const d = String(r.description || "");
  if (/unauthorized/i.test(d) || r.error_code === 404) return "봇 토큰이 맞지 않아요. BotFather가 준 토큰을 다시 확인해 주세요";
  if (/chat not found/i.test(d)) return "Chat ID를 찾을 수 없어요. 봇에게 먼저 아무 메시지나 보낸 뒤 'Chat ID 찾기'를 눌러 주세요";
  return `텔레그램 오류: ${d || "알 수 없음"}`;
}
async function telegram(env, text, kind) {
  const n = await getNotify(env);
  if (!n.telegram.token || !n.telegram.chat_id || (kind && n.kinds[kind] === false)) return;
  if (n.url) text += `\n🔗 ${n.url}/#/`;
  const r = await tg(n.telegram.token, "sendMessage", { chat_id: n.telegram.chat_id, text });
  if (!r.ok) console.error("telegram", r.description);
}

async function checkOffline(env) {
  const t = nowS();
  const rows = (await env.DB.prepare(
    "SELECT * FROM pcs WHERE last_seen IS NOT NULL AND last_seen < ? AND last_seen > ? AND offline_alerted IS NULL")
    .bind(t - OFFLINE_AFTER, t - 7 * 86400).all()).results;
  for (const pc of rows) {
    const jobs = (await env.DB.prepare("SELECT * FROM jobs WHERE pc_id = ? AND status = 'active'").bind(pc.id).all()).results;
    const gone = fmtDur(t - pc.last_seen);
    let body = `마지막 신호: ${gone} 전`;
    if (jobs.length) {
      body += "\n렌더링 중이던 작업:";
      for (const j of jobs) {
        body += `\n- ${String(j.scene || "").split(/[\\/]/).pop() || j.app} (${j.done || 0}/${j.expected ?? "?"} 프레임)`;
      }
      body += "\nPC 전원, 먹통 여부를 확인해 주세요.";
    } else {
      body += "\n렌더링 중인 작업은 없었어요.";
    }
    const title = `${jobs.length ? "🚨" : "📴"} PC 연결 끊김 · ${pc.name}`;
    await env.DB.batch([
      env.DB.prepare("UPDATE pcs SET offline_alerted = ? WHERE id = ?").bind(t, pc.id),
      env.DB.prepare("INSERT INTO events (pc_id, job_id, ts, level, kind, title, body) VALUES (?, ?, ?, ?, 'offline', ?, ?)")
        .bind(pc.id, jobs[0] ? jobs[0].id : null, t, jobs.length ? "error" : "warn", title, body),
    ]);
    // 렌더링 중이 아니었으면 조용히 기록만 (퇴근 후 PC를 끈 경우)
    if (jobs.length) await telegram(env, `${title}\n${body}`, "offline");
  }
}

// ------------------------------------------------------------------ 정리 (1시간마다)
async function cleanup(env) {
  const t = nowS();
  await env.DB.batch([
    env.DB.prepare("DELETE FROM sessions WHERE expires < ?").bind(t),
    env.DB.prepare("DELETE FROM settings WHERE key LIKE 'login_fail:%' AND json_extract(value, '$.since') < ?").bind(t - 3600),
    env.DB.prepare("DELETE FROM pair_codes WHERE expires < ?").bind(t - 86400),
    env.DB.prepare("DELETE FROM events WHERE ts < ?").bind(t - 180 * 86400),
    env.DB.prepare("DELETE FROM images WHERE (key LIKE 'thumb:%' OR key LIKE 'last:%') AND ts < ?").bind(t - 90 * 86400),
    env.DB.prepare("DELETE FROM commands WHERE created < ?").bind(t - 30 * 86400),
  ]);
}
