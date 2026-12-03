# -*- coding: utf-8 -*-
import json
from pathlib import Path

import requests

from .base import Notifier


class DiscordNotifier(Notifier):
    name = "discord"

    def __init__(self, cfg, data_dir):
        super().__init__(cfg, data_dir)
        self.url = str(self.cfg.get("webhook_url", "")).strip()
        if not self.url:
            raise ValueError("webhook_url 을 입력해 주세요")

    def send(self, text, image=None):
        if image and Path(image).exists():
            with open(image, "rb") as f:
                r = requests.post(self.url, data={"payload_json": json.dumps({"content": text[:1900]})},
                                  files={"files[0]": (Path(image).name, f, "image/jpeg")}, timeout=30)
        else:
            r = requests.post(self.url, json={"content": text[:1900]}, timeout=30)
        if r.status_code >= 300:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
