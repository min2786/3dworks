# -*- coding: utf-8 -*-
"""알림 채널 모음 + 재시도 우편함(Outbox).

메신저를 바꾸려면 config.toml 의 [notify] enabled 목록만 바꾸면 된다.
여러 개를 넣으면 모두에게 동시에 보낸다.
"""
import logging
import time

log = logging.getLogger("sidrm.notify")


def build_notifiers(cfg, data_dir):
    ncfg = cfg.get("notify", {})
    out = []
    for name in ncfg.get("enabled", []):
        c = ncfg.get(name, {})
        try:
            if name == "telegram":
                from .telegram import TelegramNotifier as C
            elif name == "discord":
                from .discord import DiscordNotifier as C
            elif name == "slack":
                from .slack import SlackNotifier as C
            elif name == "kakao_me":
                from .kakao_me import KakaoMeNotifier as C
            elif name == "console":
                from .console import ConsoleNotifier as C
            else:
                log.warning("알 수 없는 알림 채널: %s", name)
                continue
            out.append(C(c, data_dir))
            log.info("알림 채널 사용: %s", name)
        except Exception as e:
            log.error("알림 채널 '%s' 설정 오류: %s", name, e)
    return out


class Outbox:
    """전송 실패(인터넷 끊김 등) 시 메시지를 보관했다가 다시 보낸다."""

    def __init__(self, notifiers, max_attempts=30):
        self.notifiers = notifiers
        self.queue = []
        self.max_attempts = max_attempts
        self.last_error = None

    def send(self, text, image=None, only=None):
        for n in self.notifiers:
            if only is None or n is only:
                self.queue.append({"n": n, "text": text, "image": image, "tries": 0, "next": 0})
        self.flush()

    def flush(self):
        now = time.time()
        keep = []
        for m in self.queue:
            if m["next"] > now:
                keep.append(m)
                continue
            try:
                m["n"].send(m["text"], m["image"])
            except Exception as e:
                self.last_error = f"{m['n'].name}: {e}"
                m["tries"] += 1
                if m["tries"] < self.max_attempts:
                    m["next"] = now + min(300, 5 * 2 ** min(m["tries"], 6))
                    keep.append(m)
                    log.warning("%s 전송 실패(%d회째), 나중에 다시 시도: %s", m["n"].name, m["tries"], e)
                else:
                    log.error("%s 전송 포기: %s", m["n"].name, e)
        self.queue = keep

    def poll_commands(self):
        cmds = []
        for n in self.notifiers:
            try:
                cmds += [(n, c) for c in n.poll_commands()]
            except Exception as e:
                log.debug("%s 명령 확인 실패: %s", n.name, e)
        return cmds
