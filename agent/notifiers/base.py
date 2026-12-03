# -*- coding: utf-8 -*-
"""알림 채널 공통 인터페이스. 새 메신저는 이 클래스를 상속해 send()만 구현하면 된다."""


class Notifier:
    name = "base"

    def __init__(self, cfg, data_dir):
        self.cfg = cfg or {}
        self.data_dir = data_dir

    def send(self, text, image=None):
        """text: 보낼 문구, image: 첨부할 JPG 경로(없으면 None). 실패하면 예외를 던진다."""
        raise NotImplementedError

    def poll_commands(self):
        """사용자가 보낸 명령(예: '/status') 목록. 명령을 지원하지 않는 채널은 빈 목록."""
        return []
