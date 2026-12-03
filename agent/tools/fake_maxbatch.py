#!/usr/bin/env python3
"""테스트용 가짜 3dsmaxbatch: 점검 스크립트면 JSON 을, 렌더 스크립트면 프레임 PNG 와 이벤트를 만든다.
환경변수 FAKE_FAIL=카메라이름 이면 그 카메라 렌더는 중간에 비정상 종료한다."""
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
script = Path(args[0]).name
scene = args[args.index("-sceneFile") + 1]
task = args[args.index("-mxsString") + 1].split(":", 1)[1]
p = dict(l.split("=", 1) for l in Path(task).read_text(encoding="utf-8").splitlines() if "=" in l)
seq = 0

def evt(d):
    global seq
    seq += 1
    sp = Path(p["spool"])
    tmp = sp / f"evt_{time.time_ns()}q{seq:06d}.tmp"
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, tmp.with_suffix(".json"))

if script == "SID_QueueScan.ms":
    time.sleep(1)
    if "broken" in scene:
        sys.exit(1)
    Path(p["out"]).write_text(json.dumps({
        "cameras": ["Cam_A", "Cam_B", "Cam_Top"], "render_cam": "Cam_B",
        "frames": {"type": 3, "current": 0, "astart": 0, "aend": 100, "start": 0, "end": 5, "nth": 1, "pickup": ""},
        "width": 1920, "height": 1080, "renderer": "V_Ray_GPU_6", "outputs": [],
        "missing": ["D:\\tex\\wood_diffuse.jpg"] if "miss" in scene else [], "max_version": 26}), encoding="utf-8")
    sys.exit(0)

from PIL import Image
frames = [int(x) for x in p["frames"].split(",") if x]
out = p["out"]
Path(out).parent.mkdir(parents=True, exist_ok=True)
stem, ext = os.path.splitext(out)
for i, f in enumerate(frames, 1):
    time.sleep(0.6)
    if os.environ.get("FAKE_FAIL") == p["camera"] and i == 2:
        os._exit(3)
    Image.new("RGB", (64, 36), (40 * i % 255, 80, 160)).save(f"{stem}{f:04d}.png")
    evt({"type": "frame", "job": p["job"], "n": i})
evt({"type": "end", "app": "max", "job": p["job"], "frames": len(frames), "error": ""})
