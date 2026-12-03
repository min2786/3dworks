# -*- coding: utf-8 -*-
"""카카오톡 '나에게 보내기' (카카오 디벨로퍼스 메시지 API). 문구만 전송, 최대 200자."""
import json
import time
import urllib.parse
from pathlib import Path

import requests

from .base import Notifier

AUTH_URL = "https://kauth.kakao.com/oauth/authorize"
TOKEN_URL = "https://kauth.kakao.com/oauth/token"
SEND_URL = "https://kapi.kakao.com/v2/api/talk/memo/default/send"


def _token_file(data_dir):
    return Path(data_dir) / "kakao_token.json"


def setup(cfg, data_dir):
    """최초 1회: 브라우저 로그인으로 토큰 발급."""
    key = cfg["rest_api_key"]
    redirect = cfg.get("redirect_uri", "http://localhost:5000")
    url = AUTH_URL + "?" + urllib.parse.urlencode(
        {"client_id": key, "redirect_uri": redirect, "response_type": "code", "scope": "talk_message"})
    print("\n1) 아래 주소를 브라우저에서 열고 카카오 로그인 + 동의를 해 주세요:\n")
    print(url)
    print("\n2) 로그인 후 이동한 페이지는 열리지 않아도 됩니다. 주소창의 전체 주소를 복사해 붙여넣으세요.")
    back = input("\n주소: ").strip()
    code = urllib.parse.parse_qs(urllib.parse.urlparse(back).query).get("code", [back])[0]
    data = {"grant_type": "authorization_code", "client_id": key, "redirect_uri": redirect, "code": code}
    if cfg.get("client_secret"):
        data["client_secret"] = cfg["client_secret"]
    j = requests.post(TOKEN_URL, data=data, timeout=30).json()
    if "access_token" not in j:
        raise RuntimeError(f"토큰 발급 실패: {j}")
    tok = {"access_token": j["access_token"], "refresh_token": j["refresh_token"],
           "expires_at": time.time() + j.get("expires_in", 21599) - 120}
    _token_file(data_dir).write_text(json.dumps(tok), encoding="utf-8")
    print("\n카카오톡 연결 완료!")


class KakaoMeNotifier(Notifier):
    name = "kakao_me"

    def __init__(self, cfg, data_dir):
        super().__init__(cfg, data_dir)
        self.key = str(self.cfg.get("rest_api_key", "")).strip()
        self.secret = str(self.cfg.get("client_secret", "")).strip()
        self.link = str(self.cfg.get("link_url", "")).strip()
        self.file = _token_file(data_dir)
        if not self.key:
            raise ValueError("rest_api_key 를 입력해 주세요")
        if not self.file.exists():
            raise ValueError("카카오 토큰이 없습니다. start_agent.bat --setup-kakao 를 먼저 실행하세요")

    def _refresh(self, tok):
        data = {"grant_type": "refresh_token", "client_id": self.key, "refresh_token": tok["refresh_token"]}
        if self.secret:
            data["client_secret"] = self.secret
        j = requests.post(TOKEN_URL, data=data, timeout=30).json()
        if "access_token" not in j:
            raise RuntimeError(f"토큰 갱신 실패: {j}")
        tok["access_token"] = j["access_token"]
        tok["expires_at"] = time.time() + j.get("expires_in", 21599) - 120
        if j.get("refresh_token"):  # 만료가 가까우면 새 refresh_token 이 함께 온다
            tok["refresh_token"] = j["refresh_token"]
        self.file.write_text(json.dumps(tok), encoding="utf-8")

    def send(self, text, image=None):
        tok = json.loads(self.file.read_text(encoding="utf-8"))
        if time.time() > tok.get("expires_at", 0):
            self._refresh(tok)
        if len(text) > 200:
            text = text[:199] + "…"
        link = {"web_url": self.link, "mobile_web_url": self.link} if self.link else {}
        tmpl = {"object_type": "text", "text": text, "link": link}
        for attempt in range(2):
            r = requests.post(SEND_URL, headers={"Authorization": f"Bearer {tok['access_token']}"},
                              data={"template_object": json.dumps(tmpl, ensure_ascii=False)}, timeout=30)
            if r.status_code == 401 and attempt == 0:
                self._refresh(tok)
                continue
            if r.status_code >= 300:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            return
