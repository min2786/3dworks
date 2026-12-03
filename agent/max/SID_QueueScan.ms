-- SID Render Monitor : 렌더 대기열 사전 점검 (3dsmaxbatch 로 실행)
-- 씬을 열어 카메라·프레임·해상도·렌더러·출력 경로·누락 파일을 JSON 으로 남긴다.
-- 실행: 3dsmaxbatch.exe SID_QueueScan.ms -sceneFile <씬> -mxsString task:<작업 파일 경로>

-- 주의: 3ds Max 시작 폴더(startup)에 넣지 마세요. task 인자가 없으면 아무것도 하지 않아요.

fn SIDQ_taskArg = (try (maxOps.mxsCmdLineArgs[#task]) catch (undefined))

fn SIDQ_esc s = (
	s = s as string
	s = substituteString s "\\" "\\\\"
	s = substituteString s "\"" "\\\""
	s = substituteString s "\n" "\\n"
	s = substituteString s "\r" ""
	s = substituteString s "\t" " "
	"\"" + s + "\""
)

fn SIDQ_arr arr = (
	local s = "["
	for i = 1 to arr.count do (
		if i > 1 do s += ","
		s += SIDQ_esc arr[i]
	)
	s + "]"
)

fn SIDQ_params f = (
	local d = Dictionary #string
	local lines = (dotNetClass "System.IO.File").ReadAllLines f ((dotNetClass "System.Text.Encoding").UTF8)
	for ln in lines do (
		local i = findString ln "="
		if i != undefined do d[substring ln 1 (i - 1)] = substring ln (i + 1) -1
	)
	d
)

fn SIDQ_addMissing name a = (if findItem a name == 0 and a.count < 200 do append a name)

fn SIDQ_missing = (
	local miss = #()
	try (enumerateFiles SIDQ_addMissing miss #missing) catch ()
	miss
)

fn SIDQ_scan = (
	local taskFile = SIDQ_taskArg()
	local p = SIDQ_params taskFile
	local outFile = p["out"]

	local cams = #()
	for c in cameras where superClassOf c == camera do append cams c.name
	sort cams
	local rcam = ""
	try (local vc = viewport.getCamera(); if vc != undefined do rcam = vc.name) catch ()
	if rcam == "" do try (
		for i = 1 to viewport.numViews while rcam == "" do (
			viewport.activeViewport = i
			local vc = viewport.getCamera()
			if vc != undefined do rcam = vc.name
		)
	) catch ()

	local outs = #()
	if rendSaveFile and rendOutputFilename != "" do append outs rendOutputFilename
	local rname = ""
	try (
		local r = renderers.current
		rname = (classOf r) as string
		if matchPattern rname pattern:"*V_Ray*" do (
			try (if r.output_saveRawFile and r.output_rawFileName != "" do append outs r.output_rawFileName) catch ()
		)
	) catch ()

	local j = "{"
	j += "\"cameras\":" + (SIDQ_arr cams)
	j += ",\"render_cam\":" + (SIDQ_esc rcam)
	j += ",\"frames\":{\"type\":" + (rendTimeType as string)
	j += ",\"current\":" + ((sliderTime.frame as integer) as string)
	j += ",\"astart\":" + ((animationRange.start.frame as integer) as string)
	j += ",\"aend\":" + ((animationRange.end.frame as integer) as string)
	j += ",\"start\":" + ((rendStart.frame as integer) as string)
	j += ",\"end\":" + ((rendEnd.frame as integer) as string)
	j += ",\"nth\":" + (rendNThFrame as string)
	j += ",\"pickup\":" + (SIDQ_esc rendPickupFrames) + "}"
	j += ",\"width\":" + (renderWidth as string) + ",\"height\":" + (renderHeight as string)
	j += ",\"renderer\":" + (SIDQ_esc rname)
	j += ",\"outputs\":" + (SIDQ_arr outs)
	j += ",\"missing\":" + (SIDQ_arr (SIDQ_missing()))
	j += ",\"max_version\":" + (((maxVersion())[1] / 1000) as string)
	j += "}"
	local IO = dotNetClass "System.IO.File"
	IO.WriteAllText (outFile + ".tmp") j ((dotNetClass "System.Text.Encoding").UTF8)
	if IO.Exists outFile do IO.Delete outFile
	IO.Move (outFile + ".tmp") outFile
	format "SID 대기열 점검 완료: %\n" outFile
)

if SIDQ_taskArg() != undefined do (
	try (callbacks.removeScripts id:#SIDRenderMonitor) catch ()  -- 시작 스크립트의 알림 연동은 끔
	try (SIDQ_scan()) catch (format "SID 대기열 점검 실패: %\n" (getCurrentException()))
)
