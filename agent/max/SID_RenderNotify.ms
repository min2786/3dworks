-- SID Render Monitor : 3ds Max 렌더 알림 연동
-- 렌더 시작 / 프레임 완료 / 렌더 종료 때 이벤트 파일을 남겨 에이전트가 읽게 한다.
-- 설치: 3ds Max 시작 스크립트 폴더에 복사 (MAXScript Listener 에서  getDir #userStartupScripts  로 위치 확인)

global SIDRN_spool = @"C:\SIDRenderMonitor\events\"
global SIDRN_jobId = ""
global SIDRN_frames = 0
global SIDRN_seq = 0

fn SIDRN_esc s = (
	s = s as string
	s = substituteString s "\\" "\\\\"
	s = substituteString s "\"" "\\\""
	s = substituteString s "\n" "\\n"
	s
)

fn SIDRN_q s = ("\"" + (SIDRN_esc s) + "\"")

fn SIDRN_jsonArr arr = (
	local s = "["
	for i = 1 to arr.count do (
		if i > 1 do s += ","
		s += SIDRN_q arr[i]
	)
	s + "]"
)

fn SIDRN_write json = (
	try (
		(dotNetClass "System.IO.Directory").CreateDirectory SIDRN_spool
		SIDRN_seq += 1
		local stamp = ((dotNetClass "System.DateTime").Now).ToString "yyyyMMddHHmmssfffffff"
		local name = "evt_" + stamp + (formattedPrint SIDRN_seq format:"06d")
		local tmp = SIDRN_spool + name + ".tmp"
		local IO = dotNetClass "System.IO.File"
		IO.WriteAllText tmp json ((dotNetClass "System.Text.Encoding").UTF8)
		IO.Move tmp (SIDRN_spool + name + ".json")
	) catch (
		format "SID Render Monitor: 이벤트 기록 실패 %\n" (getCurrentException())
	)
)

fn SIDRN_outputs = (
	local outs = #()
	if rendSaveFile and rendOutputFilename != "" do append outs rendOutputFilename
	try (
		local r = renderers.current
		if matchPattern ((classOf r) as string) pattern:"*V_Ray*" do (
			try (if r.output_saveRawFile and r.output_rawFileName != "" do append outs r.output_rawFileName) catch ()
			try (if r.output_splitgbuffer and r.output_splitfilename != "" do append outs r.output_splitfilename) catch ()
		)
	) catch ()
	outs
)

fn SIDRN_snapshot = (
	-- 마지막 렌더 이미지를 작은 JPG 로 저장 (EXR 출력이어도 알림에 썸네일을 붙이기 위해)
	try (
		local bm = getLastRenderedImage copy:false
		if bm == undefined do return undefined
		local s = amin #(1.0, (1280.0 / (amax #(bm.width, bm.height))))
		local p = SIDRN_spool + "thumb_" + SIDRN_jobId + ".jpg"
		local nb = bitmap ((bm.width * s) as integer) ((bm.height * s) as integer) filename:p
		copy bm nb
		save nb
		close nb
		p
	) catch (undefined)
)

fn SIDRN_onPreRender = (
	-- 저장 폴더가 없으면 만들어 둔다 (없으면 V-Ray·Max 가 저장에 실패함)
	try (for o in SIDRN_outputs() do makeDir (getFilenamePath o) all:true) catch ()
	try (
		SIDRN_jobId = "max_" + (((dotNetClass "System.DateTime").Now).ToString "yyyyMMddHHmmssfff")
		SIDRN_frames = 0
		local scene = if maxFileName == "" then "" else (maxFilePath + maxFileName)
		local rname = try ((classOf renderers.current) as string) catch ("")
		local j = "{\"type\":\"start\",\"app\":\"max\",\"job\":" + (SIDRN_q SIDRN_jobId)
		j += ",\"scene\":" + (SIDRN_q scene)
		j += ",\"renderer\":" + (SIDRN_q rname)
		j += ",\"outputs\":" + (SIDRN_jsonArr (SIDRN_outputs()))
		j += ",\"timetype\":" + (rendTimeType as string)
		j += ",\"astart\":" + ((animationRange.start.frame as integer) as string)
		j += ",\"aend\":" + ((animationRange.end.frame as integer) as string)
		j += ",\"rstart\":" + ((rendStart.frame as integer) as string)
		j += ",\"rend\":" + ((rendEnd.frame as integer) as string)
		j += ",\"nth\":" + (rendNThFrame as string)
		j += ",\"pickup\":" + (SIDRN_q rendPickupFrames)
		j += ",\"width\":" + (renderWidth as string) + ",\"height\":" + (renderHeight as string) + "}"
		SIDRN_write j
	) catch (
		format "SID Render Monitor: preRender 오류 %\n" (getCurrentException())
	)
)

fn SIDRN_frameThumb n = (
	-- 프레임마다 작은 JPG(긴 변 480px)를 남겨 웹 프레임 그리드에 보여 준다 (EXR 출력이어도 보이도록)
	try (
		local bm = getLastRenderedImage copy:false
		if bm == undefined do return undefined
		local s = amin #(1.0, (480.0 / (amax #(bm.width, bm.height))))
		local p = SIDRN_spool + "thumb_" + SIDRN_jobId + "_" + (n as string) + ".jpg"
		local nb = bitmap ((bm.width * s) as integer) ((bm.height * s) as integer) filename:p
		copy bm nb
		save nb
		close nb
	) catch ()
)

fn SIDRN_onPostFrame = (
	if SIDRN_jobId != "" do (
		SIDRN_frames += 1
		SIDRN_write ("{\"type\":\"frame\",\"job\":" + (SIDRN_q SIDRN_jobId) + ",\"n\":" + (SIDRN_frames as string) + "}")
	)
)

fn SIDRN_onPostRender = (
	if SIDRN_jobId != "" do (
		-- 썸네일은 에이전트가 실제 저장된 출력 파일로 만든다
		-- (V-Ray 프레임 버퍼를 쓰면 getLastRenderedImage 가 이전 이미지를 돌려줄 수 있음)
		local j = "{\"type\":\"end\",\"job\":" + (SIDRN_q SIDRN_jobId) + ",\"frames\":" + (SIDRN_frames as string) + "}"
		SIDRN_write j
		SIDRN_jobId = ""
	)
)

-- ---------------------------------------------------------------- 원격 명령 (웹 대시보드 버튼)
-- 에이전트가 events\cmd\cmd_<번호>.txt 를 만들면 Max 가 한가할 때(2초마다) 읽어서 실행한다.
global SIDRN_cmdTimer

fn SIDRN_cmdResult id ok msg = (
	SIDRN_write ("{\"type\":\"cmd_result\",\"id\":" + id + ",\"ok\":" + (if ok then "true" else "false") + ",\"message\":" + (SIDRN_q msg) + "}")
)

fn SIDRN_existing = (
	-- 지금 렌더 설정의 출력 경로에 이미 있는 파일 (렌더 엘리먼트 포함)
	local found = #()
	for o in SIDRN_outputs() do (
		local pat = (getFilenamePath o) + (getFilenameFile o) + "*" + (getFilenameType o)
		join found (getFiles pat)
	)
	found
)

fn SIDRN_runCommand f = (
	local lines = (dotNetClass "System.IO.File").ReadAllLines f ((dotNetClass "System.Text.Encoding").UTF8)
	deleteFile f
	local id = "0"
	local act = ""
	local scene = ""
	local exists = ""
	for ln in lines do (
		local i = findString ln "="
		if i != undefined do (
			local k = substring ln 1 (i - 1)
			local v = substring ln (i + 1) -1
			case k of (
				"id": id = v
				"action": act = v
				"scene": scene = v
				"exists": exists = v
			)
		)
	)
	if SIDRN_jobId != "" then (
		SIDRN_cmdResult id false "이미 렌더 중이에요"
	) else if act == "continue" and scene != "" and (toLower (maxFilePath + maxFileName)) != (toLower scene) then (
		SIDRN_cmdResult id false ("지금 열린 씬이 달라요 (열린 씬: " + (if maxFileName == "" then "저장 안 됨" else maxFileName) + ")")
	) else if act == "render" and exists == "" and (SIDRN_existing()).count > 0 then (
		-- 출력 폴더에 기존 파일이 있으면 바로 렌더하지 않고 웹에서 선택하게 한다 (덮어쓰기 확인창에 막히지 않도록)
		local outs = SIDRN_outputs()
		SIDRN_cmdResult id false ("EXISTS:" + ((SIDRN_existing()).count as string) + ":" + (getFilenamePath outs[1]))
	) else if act == "render" or act == "continue" then (
		local oldSkip = undefined
		local oldSilent = undefined
		if act == "continue" or exists == "skip" do (
			try (oldSkip = skipRenderedFrames; skipRenderedFrames = true) catch ()
		)
		if exists == "backup" do (
			-- 기존 파일을 같은 폴더의 _이전_날짜시간 폴더로 옮긴다
			local stamp = ((dotNetClass "System.DateTime").Now).ToString "yyyyMMdd_HHmmss"
			for f in SIDRN_existing() do (
				local bdir = (getFilenamePath f) + "_이전_" + stamp + "\\"
				makeDir bdir all:true
				try ((dotNetClass "System.IO.File").Move f (bdir + (filenameFromPath f))) catch ()
			)
		)
		if exists == "overwrite" do (
			try (oldSilent = GetQuietMode(); SetQuietMode true) catch ()  -- 덮어쓰기 확인창 없이 진행
		)
		local msg = case of (
			(act == "continue"): "이미 저장된 프레임은 건너뛰고 이어서 렌더를 시작했어요"
			(exists == "backup"): "기존 파일을 _이전_ 폴더로 옮기고 렌더를 시작했어요"
			(exists == "skip"): "기존 프레임은 건너뛰고 렌더를 시작했어요"
			(exists == "overwrite"): "기존 파일을 덮어쓰며 렌더를 시작했어요"
			default: "열린 씬의 렌더를 시작했어요"
		)
		SIDRN_cmdResult id true msg
		try (max quick render) catch (format "SID Render Monitor: 렌더 시작 오류 %\n" (getCurrentException()))
		if oldSkip != undefined do (try (skipRenderedFrames = oldSkip) catch ())
		if oldSilent != undefined do (try (SetQuietMode oldSilent) catch ())
	) else (
		SIDRN_cmdResult id false ("알 수 없는 명령: " + act)
	)
)

fn SIDRN_checkCommands = (
	local files = getFiles (SIDRN_spool + "cmd\\cmd_*.txt")
	if files.count > 0 do (
		SIDRN_cmdTimer.Stop()
		for f in files do (
			try (SIDRN_runCommand f) catch (format "SID Render Monitor: 명령 처리 오류 %\n" (getCurrentException()))
		)
		SIDRN_cmdTimer.Start()
	)
)

fn SIDRN_onTick sender args = (
	try (SIDRN_checkCommands()) catch ()
)

try (SIDRN_cmdTimer.Stop()) catch ()
SIDRN_cmdTimer = dotNetObject "System.Windows.Forms.Timer"
SIDRN_cmdTimer.Interval = 2000
dotNet.addEventHandler SIDRN_cmdTimer "Tick" SIDRN_onTick
dotNet.setLifetimeControl SIDRN_cmdTimer #dotnet
SIDRN_cmdTimer.Start()

callbacks.removeScripts id:#SIDRenderMonitor
callbacks.addScript #preRender "SIDRN_onPreRender()" id:#SIDRenderMonitor
callbacks.addScript #postRenderFrame "SIDRN_onPostFrame()" id:#SIDRenderMonitor
callbacks.addScript #postRender "SIDRN_onPostRender()" id:#SIDRenderMonitor
format "SID Render Monitor: 렌더 알림 연동 켜짐 (%)\n" SIDRN_spool
