# -*- coding: utf-8 -*-
from .base import Notifier


class ConsoleNotifier(Notifier):
    """테스트용: 알림을 화면(로그)에 출력."""
    name = "console"

    def send(self, text, image=None):
        print("=" * 50)
        print(text)
        if image:
            print(f"[첨부 이미지] {image}")
        print("=" * 50, flush=True)
