# -*- coding: utf-8 -*-
"""3ds Max 없이 에이전트를 시험하는 도구. 가짜 렌더 이벤트와 이미지를 만든다.

  python tools/simulate.py                    10프레임 정상 렌더
  python tools/simulate.py --cancel-at 4      4프레임에서 취소
  python tools/simulate.py --hang-at 3        3프레임에서 멈춤 (종료 이벤트 없음)
"""
import argparse
import json
import os
import time
from pathlib import Path

from PIL import Image

seq = 0


def write(spool, data):
    global seq
    seq += 1
    name = time.strftime("evt_%Y%m%d%H%M%S") + f"{int(time.time() * 1e7) % 10**7:07d}{seq:06d}"
    tmp = spool / (name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, spool / (name + ".json"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spool", default="C:/SIDRenderMonitor/events")
    ap.add_argument("--out", default="C:/SIDRenderMonitor/sim_render/shot010")
    ap.add_argument("--frames", type=int, default=10)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--cancel-at", type=int, default=0)
    ap.add_argument("--hang-at", type=int, default=0)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--nth", type=int, default=1)
    a = ap.parse_args()
    spool, out = Path(a.spool), Path(a.out)
    spool.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    job = time.strftime("max_sim_%Y%m%d%H%M%S")
    write(spool, {"type": "start", "app": "max", "job": job, "scene": str(out.parent / (out.name + ".max")),
                  "renderer": "V_Ray_7 (시뮬레이션)", "outputs": [str(out / (out.name + "_.png"))],
                  "timetype": 3, "rstart": a.start, "rend": a.start + (a.frames - 1) * a.nth, "nth": a.nth, "astart": 0, "aend": 100})
    n = 0
    for i in range(a.frames):
        if a.cancel_at and i == a.cancel_at:
            break
        if a.hang_at and i == a.hang_at:
            print("멈춤 시뮬레이션: 종료 이벤트 없이 끝냄")
            return
        time.sleep(a.delay)
        fr = a.start + i * a.nth
        img = Image.new("RGB", (640, 360), (40 + (i * 23) % 180, 60 + (i * 11) % 120, 150))
        from PIL import ImageDraw
        ImageDraw.Draw(img).text((20, 20), f"FRAME {fr}", fill=(255, 255, 255))
        img.save(out / f"{out.name}_{fr:04d}.png")
        n += 1
        write(spool, {"type": "frame", "job": job, "n": n})
        print(f"프레임 {n}/{a.frames}")
    write(spool, {"type": "end", "job": job, "frames": n})
    print("종료 이벤트 전송")


if __name__ == "__main__":
    main()
