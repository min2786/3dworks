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
		SIDRN_frameThumb SIDRN_frames
		SIDRN_write ("{\"type\":\"frame\",\"job\":" + (SIDRN_q SIDRN_jobId) + ",\"n\":" + (SIDRN_frames as string) + "}")
	)
)

fn SIDRN_onPostRender = (
	if SIDRN_jobId != "" do (
		local thumb = SIDRN_snapshot()
		local j = "{\"type\":\"end\",\"job\":" + (SIDRN_q SIDRN_jobId) + ",\"frames\":" + (SIDRN_frames as string)
		if thumb != undefined do j += ",\"thumb\":" + (SIDRN_q thumb)
		j += "}"
		SIDRN_write j
		SIDRN_jobId = ""
	)
)

callbacks.removeScripts id:#SIDRenderMonitor
callbacks.addScript #preRender "SIDRN_onPreRender()" id:#SIDRenderMonitor
callbacks.addScript #postRenderFrame "SIDRN_onPostFrame()" id:#SIDRenderMonitor
callbacks.addScript #postRender "SIDRN_onPostRender()" id:#SIDRenderMonitor
format "SID Render Monitor: 렌더 알림 연동 켜짐 (%)\n" SIDRN_spool
