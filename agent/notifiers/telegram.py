# -*- coding: utf-8 -*-
import time
from pathlib import Path

import requests

from .base import Notifier

API = "https://api.telegram.org/bot{token}/{method}"


def _call(token, method, **kw):
    r = requests.post(API.format(token=token, method=method), timeout=30, **kw)
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    if not data.get("ok"):
        raise RuntimeError(data.get("description", r.text[:200]))
    return data["result"]


def find_chats(token):
    """봇에게 메시지를 보낸 대화방(chat_id) 목록."""
    chats = {}
    for u in _call(token, "getUpdates"):
        m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = m.get("chat")
        if c:
            chats[c["id"]] = c.get("title") or c.get("username") or c.get("first_name", "")
    return chats


class TelegramNotifier(Notifier):
    name = "telegram"

    def __init__(self, cfg, data_dir):
        super().__init__(cfg, data_dir)
        self.token = str(self.cfg.get("bot_token", "")).strip()
        self.chat = str(self.cfg.get("chat_id", "")).strip()
        if not self.token or not self.chat:
            raise ValueError("bot_token 과 chat_id 를 config.toml 에 입력해 주세요")
        self.commands = bool(self.cfg.get("commands", True))
        self.offset = None
        self._last_poll = 0.0

    def send(self, text, image=None):
        if image and Path(image).exists():
            with open(image, "rb") as f:
                _call(self.token, "sendPhoto",
                      data={"chat_id": self.chat, "caption": text[:1000]}, files={"photo": f})
            if len(text) > 1000:
                _call(self.token, "sendMessage", data={"chat_id": self.chat, "text": text[1000:4000]})
        else:
            _call(self.token, "sendMessage", data={"chat_id": self.chat, "text": text[:4000]})

    def poll_commands(self):
        if not self.commands:
            return []
        now = time.time()
        if now - self._last_poll < 3:
            return []
        self._last_poll = now
        if self.offset is None:  # 에이전트 시작 전 쌓인 메시지는 무시
            res = _call(self.token, "getUpdates", data={"offset": -1, "timeout": 0})
            self.offset = res[-1]["update_id"] + 1 if res else 0
            return []
        cmds = []
        for u in _call(self.token, "getUpdates", data={"offset": self.offset, "timeout": 0}):
            self.offset = u["update_id"] + 1
            msg = u.get("message") or u.get("channel_post") or {}
            if str(msg.get("chat", {}).get("id")) != self.chat:
                continue
            t = (msg.get("text") or "").strip()
            if t:
                cmds.append(t)
        return cmds
