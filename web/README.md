# 3dworks 웹 대시보드 (Cloudflare Worker)

- `src/index.js` : API (에이전트 연동, 로그인, 조회) + 5분마다 PC 연결 끊김 감지
- `public/` : 대시보드 화면 (빌드 없는 순수 HTML/CSS/JS, SID 아이덴티티)
- `schema.sql` : D1 스키마 (D1 `3dworks`, 이미 생성됨)

## 배포: GitHub 연결 (처음 한 번)
Cloudflare 대시보드 → Workers & Pages → **3dworks** → Settings → **Build** → Connect
- 저장소: `min2786/3dworks`, 브랜치: `main`
- **Root directory: `web`**
- Build command: 비움 / Deploy command: `npx wrangler deploy`

이후 `main` 에 push 할 때마다 자동 배포됩니다.

## 시크릿·변수 (Settings → Variables and Secrets)
| 이름 | 종류 | 값 |
|---|---|---|
| `ADMIN_PASSWORD` | Secret | 대시보드 로그인 비밀번호 |
| `TELEGRAM_BOT_TOKEN` | Secret | 에이전트와 같은 봇 토큰 (PC 연결 끊김 알림용) |
| `TELEGRAM_CHAT_ID` | Secret | 에이전트와 같은 chat_id |
| `PUBLIC_URL` | Text | 대시보드 주소 (예: `https://3dworks.min-d85.workers.dev`) |

## 로컬 개발
```
npm install
npm run db:init:local
echo ADMIN_PASSWORD=test1234 > .dev.vars
npx wrangler dev --test-scheduled
```
