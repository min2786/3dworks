-- SID 출력 : 용도 버튼 하나로 출력 포맷과 경로를 설정하는 패널
-- 경로 규칙:  프로젝트폴더\render\파일이름\파일이름_####.확장자
--   애니메이션(컴프용) : EXR (V-Ray 멀티채널 raw 파일)
--   검수·프리뷰        : PNG 8비트  →  render\파일이름_preview\
--   스틸 납품          : TIFF 16비트 (단일 프레임)
-- 설치: SID_RenderNotify.ms 와 같은 시작 스크립트 폴더에 복사.
--       툴바 버튼: Customize > Customize User Interface > Toolbars > Category "SID" > "SID 출력" 을 툴바로 끌어다 놓기

global SIDOUT_rollout

fn SIDOUT_guessProject = (
	-- 씬이 프로젝트\scenes\ 처럼 하위 폴더에 있으면 한 단계 위를 프로젝트 폴더로 본다
	if maxFilePath == "" then return ""
	local p = trimRight maxFilePath "\\"
	local leaf = toLower (filenameFromPath p)
	if findItem #("scenes", "scene", "max", "3dsmax", "3d", "maxfiles", "maxfile") leaf > 0 then getFilenamePath p else (p + "\\")
)

fn SIDOUT_getStored = (
	local i = fileProperties.findProperty #custom "SID_Project"
	if i > 0 then (fileProperties.getPropertyValue #custom i) else ""
)

fn SIDOUT_apply mode projDir baseName = (
	if maxFileName == "" do (messageBox "씬을 먼저 저장해 주세요." title:"SID 출력"; return undefined)
	if baseName == "" do (messageBox "파일 이름을 입력해 주세요." title:"SID 출력"; return undefined)
	if projDir == "" or not (doesFileExist projDir) do (messageBox "프로젝트 폴더를 확인해 주세요." title:"SID 출력"; return undefined)
	if not (matchPattern projDir pattern:"*\\") do projDir += "\\"

	local r = renderers.current
	local isVray = matchPattern ((classOf r) as string) pattern:"*V_Ray*"
	local folderName = if mode == #preview then (baseName + "_preview") else baseName
	local dir = projDir + "render\\" + folderName + "\\"

	if (doesFileExist dir) and (getFiles (dir + "*.*")).count > 0 do (
		local ans = yesNoCancelBox ("이미 파일이 있는 폴더예요:\n" + dir + "\n\n예: 덮어쓰기\n아니요: 새 버전 폴더(_v2, _v3...)에 저장\n취소: 그만두기") title:"SID 출력"
		if ans == #cancel do return undefined
		if ans == #no do (
			local v = 2
			while doesFileExist (projDir + "render\\" + folderName + "_v" + (v as string) + "\\") do v += 1
			folderName = folderName + "_v" + (v as string)
			dir = projDir + "render\\" + folderName + "\\"
		)
	)
	makeDir dir all:true

	local wasOpen = renderSceneDialog.isOpen()
	renderSceneDialog.close()
	local outPath = undefined
	case mode of (
		#anim: (
			outPath = dir + folderName + "_.exr"
			if isVray then (
				try (
					r.output_saveRawFile = true
					r.output_rawFileName = outPath
					rendSaveFile = false
				) catch (
					messageBox "V-Ray 출력 설정을 바꾸지 못했어요. V-Ray 버전을 확인해 주세요." title:"SID 출력"
					outPath = undefined
				)
			) else (
				rendSaveFile = true
				rendOutputFilename = outPath
			)
		)
		#preview: (
			outPath = dir + folderName + "_.png"
			try (pngio.setType #true24; pngio.setAlpha false) catch ()
			if isVray do try (r.output_saveRawFile = false) catch ()
			rendSaveFile = true
			rendOutputFilename = outPath
		)
		#still: (
			outPath = dir + folderName + ".tif"
			try (TIF.setType #color; TIF.set16bit true; TIF.setAlpha #true) catch ()
			if isVray do try (r.output_saveRawFile = false) catch ()
			rendTimeType = 1
			rendSaveFile = true
			rendOutputFilename = outPath
		)
	)
	if wasOpen do renderSceneDialog.open()
	outPath
)

rollout SIDOUT_rollout "SID 출력" width:300 (
	label lblInfo "용도를 고르면 출력 포맷과 경로가 자동으로 설정돼요." align:#left
	edittext etProj "프로젝트 폴더" labelOnTop:true
	button btnBrowse "폴더 선택..." width:90 align:#right
	edittext etName "파일 이름" labelOnTop:true
	button btnAnim "애니메이션 · 컴프용 EXR" width:270 height:34
	button btnPrev "검수 · 프리뷰 PNG" width:270 height:34
	button btnStill "스틸 납품 · TIFF 16비트" width:270 height:34
	edittext etResult "설정된 출력 경로" labelOnTop:true readOnly:true
	button btnOpen "출력 폴더 열기" width:120

	local lastDir = ""

	fn refresh = (
		local s = SIDOUT_getStored()
		etProj.text = if s != "" then s else (SIDOUT_guessProject())
		etName.text = getFilenameFile maxFileName
	)

	fn run mode = (
		local p = SIDOUT_apply mode etProj.text etName.text
		if p != undefined do (
			fileProperties.addProperty #custom "SID_Project" etProj.text  -- 씬에 프로젝트 폴더 기억
			etResult.text = p
			lastDir = getFilenamePath p
		)
	)

	on SIDOUT_rollout open do refresh()
	on btnBrowse pressed do (
		local d = getSavePath caption:"프로젝트 폴더 선택" initialDir:etProj.text
		if d != undefined do etProj.text = d + "\\"
	)
	on btnAnim pressed do run #anim
	on btnPrev pressed do run #preview
	on btnStill pressed do run #still
	on btnOpen pressed do (if lastDir != "" do shellLaunch "explorer.exe" lastDir)
)

macroScript SID_Output category:"SID" buttonText:"SID 출력" tooltip:"SID 출력 프리셋 (포맷·경로 자동 설정)" (
	try (destroyDialog SIDOUT_rollout) catch ()
	createDialog SIDOUT_rollout
)
