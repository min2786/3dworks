# -*- coding: utf-8 -*-
"""CHANGELOG.md 에서 해당 버전 부분만 뽑아 릴리스 노트로 출력."""
import sys
from pathlib import Path

ver = sys.argv[1]
text = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
out, on = [], False
for line in text.splitlines():
    if line.startswith("## "):
        on = line[3:].strip() == ver
        continue
    if on:
        out.append(line)
sys.stdout.reconfigure(encoding="utf-8")
print("\n".join(out).strip() or f"SID 렌더 모니터 {ver}")
