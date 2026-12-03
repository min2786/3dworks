# 3dworks — SID Render Monitor

3ds Max(V-Ray)·After Effects 렌더 상태를 감시하고 웹과 텔레그램으로 알려 주는 시스템.

| 폴더 | 내용 | 단계 |
|---|---|---|
| `agent/` | 윈도우 PC 앱(트레이·설정·자동 업데이트), 3ds Max·AE 연동 스크립트, SID 출력 패널 | 1-A ✅ |
| `installer/` | Inno Setup 설치 파일 스크립트 | |
| `.github/workflows/` | 윈도우 설치 파일 자동 빌드·릴리스 (`agent/version.py` 를 올리면 새 릴리스) | |
| `web/` | Cloudflare Worker `3dworks` 웹 대시보드 (PC 목록, 프레임 그리드, 리포트) | 1-B ✅ |
| `brand/` | SID 로고, 마크, 디자인 토큰 | |

설치: [Releases](https://github.com/min2786/3dworks/releases) 에서 `SIDRenderMonitor-Setup.exe` · 사용법: [agent/README.md](agent/README.md)

## 로드맵
- **1-A** 에이전트 + 텔레그램 알림 (시작·진행·완료·취소·크래시·멈춤·디스크), SID 출력 패널, AE 백그라운드 렌더
- **1-B** 웹 대시보드: PC 추가(연결 코드), 스크린샷, Max 프레임 그리드, V-Ray 진행률, 문제 타임라인, SID Remote 링크
- **1-C** 멈춤 원인 분석, 종료 유형 분류, 이미지 검사(검정·깨짐·누락), 렌더 전 사전 점검, 완료 리포트
- **2차** 텔레그램 승인 버튼으로 이어서 렌더
- **3차** 프로그램 종료·먹통 시 재실행 후 이어서 렌더
