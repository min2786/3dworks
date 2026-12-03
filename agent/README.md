# SID Render Monitor (1-A)

3ds Max(V-Ray)·After Effects 렌더를 감시해서 텔레그램으로 알려 주는 프로그램입니다.

| 상황 | 알림 |
|---|---|
| 렌더가 1분 넘게 계속됨 | 🎬 렌더 시작 (출력 저장이 꺼져 있으면 ⚠️ 경고) |
| 25% / 50% / 75% | ⏳ 진행률 · 남은 시간 |
| 정상 완료 | ✅ 완료 + 마지막 프레임 썸네일 |
| 렌더 중 취소·중단 | ⏹️ 몇 프레임에서 멈췄는지 |
| 프로그램이 렌더 중에 꺼짐 | 💥 크래시 의심 |
| 새 프레임이 안 나옴 / CPU를 안 씀 | ⚠️ 멈춤 의심 (오류 창 확인 안내) |
| AE 백그라운드 렌더 오류 | ❌ 오류 내용 |
| 출력 드라이브 용량 부족 | 💾 디스크 경고 |

텔레그램에서 `/status` 를 보내면 지금 진행 상황과 최신 프레임 이미지를 답해 줍니다.

---

## 설치 (처음 한 번)

### 1. 파이썬 설치
[python.org](https://www.python.org/downloads/) 에서 Python 3.11 이상을 설치합니다.
설치 첫 화면에서 **"Add python.exe to PATH"** 를 꼭 체크하세요.

### 2. 프로그램 폴더
이 폴더를 **`C:\SIDRenderMonitor`** 로 복사합니다. (스크립트들이 이 경로를 기준으로 동작합니다)

### 3. 텔레그램 봇 만들기
1. 텔레그램에서 **@BotFather** 를 찾아 `/newbot` → 봇 이름 입력 → **토큰**을 받습니다.
2. `config.example.toml` 을 복사해 **`config.toml`** 로 이름을 바꾸고, `bot_token` 에 토큰을 붙여넣습니다.
3. 방금 만든 봇과의 대화창을 열어 아무 메시지나 보냅니다. (팀 그룹에서 받으려면 봇을 그룹에 초대하고 그룹에 메시지를 보냅니다)
4. `start_agent.bat --find-chat` 을 실행하면 `chat_id = ...` 가 나옵니다. 그 숫자를 `config.toml` 의 `chat_id` 에 넣습니다.

> 명령 프롬프트에서 실행: 폴더 주소창에 `cmd` 입력 → `start_agent.bat --find-chat`

### 4. 알림 테스트
`start_agent.bat --test` → 텔레그램에 테스트 메시지와 샘플 이미지가 오면 성공입니다.

### 5. 자동 실행 등록
`install_autostart.bat` 을 더블클릭합니다. 필요한 패키지를 설치하고, 윈도우를 켤 때마다 에이전트가 화면 없이 자동 실행되도록 등록합니다.
(해제: `uninstall_autostart.bat`)

### 6. 3ds Max 연동
1. 3ds Max 에서 MAXScript Listener(F11)를 열고 `getDir #userStartupScripts` 를 입력해 폴더 위치를 확인합니다.
2. `max` 폴더의 **`SID_RenderNotify.ms`**, **`SID_Output.ms`** 두 파일을 그 폴더에 복사합니다.
3. 3ds Max 를 재시작하면 Listener 에 `SID Render Monitor: 렌더 알림 연동 켜짐` 이 표시됩니다.
4. **SID 출력 버튼 달기:** Customize > Customize User Interface > Toolbars 탭 > Category **SID** > **SID 출력** 을 툴바로 끌어다 놓습니다.

### 7. After Effects 연동
1. **편집 > 환경설정 > 스크립팅 및 표현식** 에서 **"스크립트가 파일을 쓰고 네트워크에 액세스하도록 허용"** 을 켭니다.
2. `ae` 폴더의 **`SID_Render_AE.jsx`** 를
   `C:\Program Files\Adobe\Adobe After Effects (버전)\Support Files\Scripts\ScriptUI Panels\` 에 복사합니다. (관리자 권한 필요)
3. AE 를 재시작하고 **창(Window) 메뉴 > SID_Render_AE.jsx** 를 열어 패널을 원하는 곳에 붙입니다.

---

## 사용법

### 3ds Max: SID 출력 패널
렌더 전에 **SID 출력** 버튼 → 용도 버튼 하나만 누르면 포맷과 경로가 자동으로 설정됩니다.

| 버튼 | 포맷 | 저장 위치 |
|---|---|---|
| 애니메이션 · 컴프용 EXR | V-Ray 멀티채널 EXR | `프로젝트\render\파일이름\파일이름_0000.exr` |
| 검수 · 프리뷰 PNG | PNG 8비트 | `프로젝트\render\파일이름_preview\` |
| 스틸 납품 · TIFF 16비트 | TIFF 16비트, 현재 프레임 1장 | `프로젝트\render\파일이름\파일이름.tif` |

- **프로젝트 폴더**는 씬 위치로 자동 추정합니다. 씬이 `프로젝트\scenes\` 같은 하위 폴더에 있으면 한 단계 위를 프로젝트로 봅니다. 한 번 지정하면 씬 파일에 기억됩니다.
- 이미 파일이 있는 폴더면 **덮어쓰기 / 새 버전 폴더(_v2, _v3…)** 중에서 고를 수 있습니다.
- 렌더는 평소처럼 Render 버튼으로 하면 되고, 알림은 자동입니다.

### After Effects: 백그라운드 렌더
1. 평소처럼 렌더 대기열에 컴프를 넣고 출력 설정을 합니다.
2. 패널의 **[백그라운드 렌더 + 알림]** 을 누릅니다. 프로젝트를 저장한 뒤 에이전트가 aerender 로 백그라운드 렌더를 시작합니다.
3. **AE 는 계속 작업에 쓸 수 있습니다.** 같은 항목을 AE 의 Render 버튼으로 또 렌더하지 마세요.

### 텔레그램 명령
- `/status` (또는 `상태`) : 진행 중인 렌더, 진행률, 남은 시간, 최신 프레임 이미지
- `/help` : 도움말

---

## 설정 (`config.toml`)
| 항목 | 기본값 | 설명 |
|---|---|---|
| `start_notify_after_seconds` | 60 | 이 시간보다 짧은 테스트 렌더는 시작 알림을 생략 |
| `progress_every_percent` | 25 | 진행률 알림 간격 (0 이면 끔) |
| `stall_minutes_min` / `stall_factor` | 20분 / 3배 | 새 프레임이 "20분"과 "평균 프레임 시간 x 3" 중 긴 시간 동안 안 나오면 멈춤 경고 |
| `apps.max.cpu_idle_check` | true | V-Ray **GPU** 렌더를 주로 쓰면 false 로 바꾸세요 (CPU 를 거의 안 써서 오경보가 납니다) |
| `disk_warn_gb` | 20 | 출력 드라이브 남은 용량 경고 기준 |
| `notify.enabled` | telegram | 다른 메신저로 바꾸거나 여러 개를 동시에 쓸 수 있습니다 (discord, slack, kakao_me) |

## 문제 해결
- **알림이 안 와요:** `data\agent.log` 를 확인하세요. `start_agent.bat --test` 로 연결을 먼저 확인합니다.
- **Max 에서 연동 메시지가 안 보여요:** 두 .ms 파일이 `getDir #userStartupScripts` 폴더에 있는지 확인하세요.
- **에이전트가 이미 실행 중이라고 나와요:** 자동 실행된 에이전트가 돌고 있는 것입니다. 정상입니다.
- 렌더 중에는 윈도우 절전 모드로 들어가지 않도록 에이전트가 막아 줍니다. 다만 **윈도우 업데이트 자동 재시작**은 막지 못하니, 설정 > Windows 업데이트 > 사용 시간을 렌더 시간대까지 넓혀 두세요.

## 알려진 한계 (1-A)
- 한 장짜리 스틸 렌더를 중간에 취소하면 "완료"로 표시될 수 있습니다. (프레임 수로 구분할 수 없음)
- 웹 대시보드, 스크린샷, 이미지 검사(검정·깨짐), 상세 원인 분석은 1-B·1-C 에서 추가됩니다.
