; SID 렌더 모니터 설치 파일 (Inno Setup 6)
; GitHub Actions 에서 APP_VERSION 환경변수로 버전을 넘겨받아 빌드한다.
#define AppVer GetEnv("APP_VERSION")
#if AppVer == ""
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{8C6C1D2B-5B3E-4C8E-9C1F-3D3D0A7E1A11}
AppName=SID 렌더 모니터
AppVersion={#AppVer}
AppVerName=SID 렌더 모니터 {#AppVer}
AppPublisher=SID
AppPublisherURL=https://3dworks.min-d85.workers.dev
VersionInfoVersion={#AppVer}
; 사용자 폴더에 설치 → 관리자 권한(UAC) 없이 설치·자동 업데이트
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\SID Render Monitor
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=..\dist-installer
OutputBaseFilename=SIDRenderMonitor-Setup
SetupIconFile=..\agent\assets\sid.ico
UninstallDisplayIcon={app}\SIDRenderMonitor.exe
UninstallDisplayName=SID 렌더 모니터
WizardStyle=modern
WizardImageFile=..\agent\assets\wizard.bmp,..\agent\assets\wizard@2x.bmp
WizardSmallImageFile=..\agent\assets\wizard_small.bmp,..\agent\assets\wizard_small@2x.bmp
CloseApplications=force
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes

[Languages]
#ifexist "compiler:Languages\Korean.isl"
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "autostart"; Description: "Windows 시작 시 자동 실행 (권장)"
Name: "desktopicon"; Description: "바탕화면 바로가기 만들기"; Flags: unchecked

[Files]
Source: "..\dist\SIDRenderMonitor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SID 렌더 모니터"; Filename: "{app}\SIDRenderMonitor.exe"
Name: "{autoprograms}\SID 렌더 모니터 설정"; Filename: "{app}\SIDRenderMonitor.exe"; Parameters: "--settings"
Name: "{autodesktop}\SID 렌더 모니터"; Filename: "{app}\SIDRenderMonitor.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SID Render Monitor"; ValueData: """{app}\SIDRenderMonitor.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[InstallDelete]
; 예전(스크립트 설치 시절) 시작프로그램 VBS: 폴더가 없어져 로그인 때 오류 창이 뜨므로 지움
Type: files; Name: "{userstartup}\SIDRenderMonitor.vbs"

[Run]
Filename: "{app}\SIDRenderMonitor.exe"; Parameters: "--install-scripts --quiet"; Flags: runhidden waituntilterminated; StatusMsg: "3ds Max·After Effects 스크립트 설치 중..."
Filename: "{app}\SIDRenderMonitor.exe"; Description: "SID 렌더 모니터 실행"; Flags: nowait postinstall

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM SIDRenderMonitor.exe"; Flags: runhidden; RunOnceId: "KillApp"
