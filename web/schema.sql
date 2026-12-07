-- 3dworks D1 스키마
CREATE TABLE IF NOT EXISTS pcs (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL,
  created INTEGER NOT NULL,
  last_seen INTEGER,
  info TEXT,               -- JSON: cpu, ram, disks, apps, vray, agent 버전
  remote_url TEXT,         -- SID Remote 접속 주소
  shot_ts INTEGER,         -- 마지막 스크린샷 시각
  offline_alerted INTEGER, -- 연결 끊김 알림을 보낸 시각
  queue TEXT,              -- JSON: 렌더 대기열 요약
  queue_ts INTEGER
);
CREATE TABLE IF NOT EXISTS pair_codes (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  expires INTEGER NOT NULL,
  pc_id TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  pc_id TEXT NOT NULL,
  app TEXT, scene TEXT, renderer TEXT,
  status TEXT,             -- active | finished
  result TEXT,             -- ok | partial | stopped | error | crash | unknown
  expected INTEGER, done INTEGER,
  frames TEXT,             -- JSON: 프레임 번호 목록 또는 {start,end,nth}
  states TEXT,             -- 프레임별 상태 문자열: D 완료, R 렌더 중, Q 남음, X 문제
  frame_secs TEXT,         -- JSON: 프레임별 소요 초
  outputs TEXT, items TEXT,
  started INTEGER, ended INTEGER, updated INTEGER,
  warned TEXT, avg REAL, eta REAL,
  stage TEXT,              -- JSON: V-Ray 단계/퍼센트
  paused INTEGER,          -- 원격 일시정지 중이면 1
  camera TEXT,             -- 렌더 대기열 작업의 카메라
  disk TEXT                -- JSON: 출력 드라이브 남은 용량·남은 프레임에 필요한 용량 (GB)
);
-- 기존 DB 업그레이드 (v1.5.0):
--   ALTER TABLE pcs ADD COLUMN queue TEXT; ALTER TABLE pcs ADD COLUMN queue_ts INTEGER;
--   ALTER TABLE jobs ADD COLUMN camera TEXT;
--   (v1.6.7) ALTER TABLE jobs ADD COLUMN disk TEXT;
CREATE INDEX IF NOT EXISTS jobs_pc ON jobs(pc_id, started DESC);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pc_id TEXT NOT NULL,
  job_id TEXT,
  ts INTEGER NOT NULL,
  level TEXT NOT NULL,     -- info | ok | warn | error
  kind TEXT,
  title TEXT,
  body TEXT
);
CREATE INDEX IF NOT EXISTS events_pc ON events(pc_id, ts DESC);
CREATE INDEX IF NOT EXISTS events_job ON events(job_id, ts);
CREATE TABLE IF NOT EXISTS images (
  key TEXT PRIMARY KEY,    -- shot:<pc> | thumb:<job>:<frame> | last:<job>
  data BLOB NOT NULL,
  mime TEXT NOT NULL,
  ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (   -- 웹에서 보낸 원격 명령
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pc_id TEXT NOT NULL,
  job_id TEXT,
  action TEXT NOT NULL,    -- stop | pause | resume | start | continue | rerender
  args TEXT,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | done | failed | expired
  result TEXT,
  done_at INTEGER
);
CREATE INDEX IF NOT EXISTS commands_pc ON commands(pc_id, status);

CREATE TABLE IF NOT EXISTS settings (      -- 웹에서 바꾼 관리자 비밀번호(PBKDF2 해시), 로그인 실패 횟수 등
  key TEXT PRIMARY KEY,
  value TEXT
);
