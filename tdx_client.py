"""TDX (Transport Data eXchange) 客戶端

負責 OAuth2 client_credentials 認證、token 快取、API 呼叫。
沒有金鑰時可降級到匿名模式（部分 endpoint 有更嚴格的速率限制）。
"""

from __future__ import annotations

import json
import os
import ssl
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Optional

TDX_AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
TDX_API_BASE_V3 = "https://tdx.transportdata.tw/api/basic/v3"
TDX_API_BASE_V2 = "https://tdx.transportdata.tw/api/basic/v2"
TDX_API_BASE = TDX_API_BASE_V3  # 預設 v3

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")


def _build_ssl_context() -> ssl.SSLContext:
    """進 TDX 用的 SSL context。

    Python 3.13 加強了根憑證 BasicConstraints critical flag 検查，
    預設下 TDX 的憑證鏈會失敗。依序試：
      1. truststore 套件（使用 Windows 系統憑證庫，最佳解法）
      2. 預設 context
      3. unverified context（為了能領公開資料）
    """
    try:
        import truststore  # type: ignore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass

    ctx = ssl.create_default_context()
    try:
        # 試探憑證是否能用
        test_req = urllib.request.Request(TDX_AUTH_URL.replace("/token", "/.well-known/openid-configuration"))
        urllib.request.urlopen(test_req, context=ctx, timeout=5).read()
        return ctx
    except Exception:
        # fallback 到 unverified（只用於公開資料的 TDX）
        unverified = ssl.create_default_context()
        unverified.check_hostname = False
        unverified.verify_mode = ssl.CERT_NONE
        return unverified


_SSL_CTX: Optional[ssl.SSLContext] = None


def _get_ssl_ctx() -> ssl.SSLContext:
    global _SSL_CTX
    if _SSL_CTX is None:
        _SSL_CTX = _build_ssl_context()
    return _SSL_CTX


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        return {}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


class TDXClient:
    def __init__(self, client_id: Optional[str] = None, client_secret: Optional[str] = None):
        cfg = load_config()
        self.client_id = client_id or cfg.get("tdx_client_id") or os.environ.get("TDX_CLIENT_ID")
        self.client_secret = (
            client_secret or cfg.get("tdx_client_secret") or os.environ.get("TDX_CLIENT_SECRET")
        )
        self._token: Optional[str] = None
        self._token_expire_at: float = 0.0
        self._lock = threading.Lock()
        self._cache: dict = {}

    def has_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _fetch_token(self) -> str:
        body = urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            TDX_AUTH_URL,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15, context=_get_ssl_ctx()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self._token = data["access_token"]
        self._token_expire_at = time.time() + float(data.get("expires_in", 1800)) - 60
        return self._token

    def get_token(self) -> Optional[str]:
        if not self.has_credentials():
            return None
        with self._lock:
            if self._token and time.time() < self._token_expire_at:
                return self._token
            return self._fetch_token()

    def get(self, path: str, params: Optional[dict] = None, version: str = "v3") -> Any:
        """打 TDX API。path 例：'/Rail/TRA/DailyTrainTimetable/Today'

        version: 'v3'（預設）或 'v2'。THSR 的 Station / AvailableSeat 只在 v2 提供。
        """
        # path 可能含中文（站名），先 percent-encode 避免 urllib ascii encode 失敗
        safe_path = urllib.parse.quote(path, safe="/$,:")
        base = TDX_API_BASE_V2 if version == "v2" else TDX_API_BASE_V3
        url = base + safe_path
        params = dict(params or {})
        params.setdefault("$format", "JSON")
        query = urllib.parse.urlencode(params, safe="$,")
        full_url = f"{url}?{query}"
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        token = self.get_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(full_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30, context=_get_ssl_ctx()) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"TDX API {path} 回傳 {e.code}: {err_body[:300]}"
            ) from e


    def get_cached(self, path: str, params: Optional[dict] = None,
                   version: str = "v3", ttl: int = 300) -> Any:
        """同 get()，但結果在 ttl 秒內以記憶體 cache 重用，避開 TDX rate limit。"""
        key = (version, path, tuple(sorted((params or {}).items())))
        now = time.time()
        with self._lock:
            ent = self._cache.get(key)
            if ent and ent[0] > now:
                return ent[1]
        data = self.get(path, params, version)
        with self._lock:
            self._cache[key] = (now + ttl, data)
        return data


_singleton: Optional[TDXClient] = None
_singleton_lock = threading.Lock()


def get_client() -> TDXClient:
    global _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = TDXClient()
        return _singleton
