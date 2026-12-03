-- SID Render Monitor : 렌더 대기열 백그라운드 렌더 (3dsmaxbatch 로 실행)
-- 작업 파일(job/camera/frames/out/spool)을 읽어 지정한 카메라·프레임을 렌더하고 진행 이벤트를 남긴다.
-- 실행: 3dsmaxbatch.exe SID_QueueRender.ms -sceneFile <씬> -mxsString task:<작업 파일 경로>

-- 주의: 3ds Max 시작 폴더(startup)에 넣지 마세요. task 인자가 없으면 아무것도 하지 않아요.

global SIDQ_spool = ""
global SIDQ_job = ""
global SIDQ_done = 0
global SIDQ_seq = 0

fn SIDQ_taskArg = (try (maxOps.mxsCmdLineArgs[#task]) catch (undefined))

fn SIDQ_esc s = (
	s = s as string
	s = substituteString s "\\" "\\\\"
	s = substituteString s "\"" "\\\""
	s = substituteString s "\n" "\\n"
	s = substituteString s "\r" ""
	"\"" + s + "\""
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

fn SIDQ_write json = (
	try (
		SIDQ_seq += 1
		local stamp = ((dotNetClass "System.DateTime").Now).ToString "yyyyMMddHHmmssfffffff"
		local name = "evt_" + stamp + "q" + (formattedPrint SIDQ_seq format:"06d")
		local IO = dotNetClass "System.IO.File"
		IO.WriteAllText (SIDQ_spool + name + ".tmp") json ((dotNetClass "System.Text.Encoding").UTF8)
		IO.Move (SIDQ_spool + name + ".tmp") (SIDQ_spool + name + ".json")
	) catch (format "SID 대기열: 이벤트 기록 실패 %\n" (getCurrentException()))
)

fn SIDQ_frameEvent = (
	SIDQ_write ("{\"type\":\"frame\",\"job\":" + (SIDQ_esc SIDQ_job) + ",\"n\":" + (SIDQ_done as string) + "}")
)

fn SIDQ_onFrame = (
	SIDQ_done += 1
	SIDQ_frameEvent()
)

-- "0,1,2,3,10,20,30" → #(#(0,3,1), #(10,30,10))  (시작, 끝, 간격) 묶음
fn SIDQ_runs list = (
	local runs = #()
	local i = 1
	while i <= list.count do (
		local a = list[i]
		local stp = 1
		local b = a
		if i < list.count do (
			stp = list[i + 1] - a
			if stp <= 0 do stp = 1
		)
		local k = i
		while k < list.count and (list[k + 1] - list[k]) == stp do k += 1
		b = list[k]
		append runs #(a, b, stp)
		i = k + 1
	)
	runs
)

fn SIDQ_render = (
	local p = SIDQ_params (SIDQ_taskArg())
	SIDQ_spool = p["spool"]
	SIDQ_job = p["job"]
	local frames = for s in (filterString p["frames"] ",") collect (s as integer)
	local cam = if p["camera"] != "" then getNodeByName p["camera"] exact:true else undefined
	if p["camera"] != "" and cam == undefined do throw ("카메라를 찾지 못했어요: " + p["camera"])

	local out = p["out"]
	local useMaxOut = true
	if out != "" do (
		makeDir (getFilenamePath out) all:true
		try (
			local r = renderers.current
			if matchPattern ((classOf r) as string) pattern:"*V_Ray*" and r.output_saveRawFile do (
				r.output_rawFileName = out  -- V-Ray 출력(EXR 등)을 쓰는 씬은 V-Ray 쪽 경로를 바꾼다
				useMaxOut = false
			)
		) catch ()
	)

	callbacks.addScript #postRenderFrame "SIDQ_onFrame()" id:#SIDQueue
	local before = 0
	for run in (SIDQ_runs frames) do (
		local count = (run[2] - run[1]) / run[3] + 1
		if out != "" and useMaxOut then (
			if cam != undefined then
				render camera:cam fromframe:run[1] toframe:run[2] nthframe:run[3] outputfile:out vfb:false progressbar:false quiet:true missingExtFilesAction:#logmsg
			else
				render fromframe:run[1] toframe:run[2] nthframe:run[3] outputfile:out vfb:false progressbar:false quiet:true missingExtFilesAction:#logmsg
		) else (
			if cam != undefined then
				render camera:cam fromframe:run[1] toframe:run[2] nthframe:run[3] vfb:false progressbar:false quiet:true missingExtFilesAction:#logmsg
			else
				render fromframe:run[1] toframe:run[2] nthframe:run[3] vfb:false progressbar:false quiet:true missingExtFilesAction:#logmsg
		)
		before += count
		if SIDQ_done < before do (  -- 프레임 콜백이 안 오는 환경 대비
			SIDQ_done = before
			SIDQ_frameEvent()
		)
	)
	callbacks.removeScripts id:#SIDQueue
)

global SIDQ_err = ""
if SIDQ_taskArg() != undefined do (
	try (callbacks.removeScripts id:#SIDRenderMonitor) catch ()  -- 시작 스크립트의 알림 연동은 끔
	callbacks.removeScripts id:#SIDQueue
	try (SIDQ_render()) catch (SIDQ_err = getCurrentException(); format "SID 대기열 렌더 실패: %\n" SIDQ_err)
	if SIDQ_spool != "" do (
		local msg = "{\"type\":\"end\",\"app\":\"max\",\"job\":" + (SIDQ_esc SIDQ_job)
		msg += ",\"frames\":" + (SIDQ_done as string)
		msg += ",\"error\":" + (SIDQ_esc SIDQ_err) + "}"
		SIDQ_write msg
	)
)
