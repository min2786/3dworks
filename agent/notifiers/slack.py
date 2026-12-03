# -*- coding: utf-8 -*-
import requests

from .base import Notifier


class SlackNotifier(Notifier):
    """슬랙 Incoming Webhook (이미지 첨부는 지원하지 않아 문구만 전송)."""
    name = "slack"

    def __init__(self, cfg, data_dir):
        super().__init__(cfg, data_dir)
        self.url = str(self.cfg.get("webhook_url", "")).strip()
        if not self.url:
            raise ValueError("webhook_url 을 입력해 주세요")

    def send(self, text, image=None):
        r = requests.post(self.url, json={"text": text}, timeout=30)
        if r.status_code >= 300:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
