"""Vercel serverless entry — 把所有 /api/* GET 請求 route 到這裡。

本機 app.py 仍可單獨跑（含 watcher 監控）。Vercel 上跑這個 handler，沒有
背景執行緒，所以監控功能在 deploy 版會被前端隱藏。

環境變數：
  TDX_CLIENT_ID, TDX_CLIENT_SECRET — TDX 認證金鑰
"""

import json
import os
import sys
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler

# 讓 sibling 模組（tdx_client, tra_service, thsr_service）能被 import
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import tdx_client  # noqa: E402
import tra_service  # noqa: E402
import thsr_service  # noqa: E402


def _json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)


def _route(path: str, qs: dict):
    g = lambda k, default=None: (qs.get(k) or [default])[0]

    if path == "/api/status":
        c = tdx_client.get_client()
        return 200, {
            "has_credentials": c.has_credentials(),
            "config_path": "(Vercel env)",
            "deployed": True,
        }

    if path == "/api/stations/all":
        try:
            tra = tra_service.list_stations()
        except Exception:
            tra = []
        try:
            thsr = thsr_service.list_stations()
        except Exception:
            thsr = []
        return 200, {"tra": tra, "thsr": thsr}

    if path == "/api/tra/stations":
        return 200, tra_service.list_stations()

    if path == "/api/tra/od":
        o, d = g("o", ""), g("d", "")
        dt = g("date")
        if not o or not d:
            return 400, {"error": "缺少 o 或 d"}
        return 200, tra_service.od_timetable(o, d, dt)

    if path == "/api/tra/liveboard":
        s = g("station", "")
        if not s:
            return 400, {"error": "缺少 station"}
        return 200, tra_service.station_liveboard(s)

    if path == "/api/tra/delays":
        return 200, tra_service.train_delays(
            train_no=g("train_no"),
            min_delay=int(g("min_delay", "0") or 0),
        )

    if path == "/api/tra/fare":
        o, d = g("o", ""), g("d", "")
        if not o or not d:
            return 400, {"error": "缺少 o 或 d"}
        return 200, tra_service.od_fare(o, d)

    if path == "/api/tra/train":
        tn = g("train_no", "")
        if not tn:
            return 400, {"error": "缺少 train_no"}
        return 200, tra_service.train_detail(tn, g("date"))

    if path == "/api/tra/shapes":
        return 200, tra_service.list_shapes()

    if path == "/api/tra/position":
        tn = g("train_no", "")
        if not tn:
            return 400, {"error": "缺少 train_no"}
        return 200, tra_service.train_current_position(tn) or {}

    if path == "/api/thsr/stations":
        return 200, thsr_service.list_stations()

    if path == "/api/thsr/seats":
        return 200, thsr_service.available_seats(origin=g("origin"))

    if path == "/api/thsr/fare":
        o, d = g("o", ""), g("d", "")
        if not o or not d:
            return 400, {"error": "缺少 o 或 d"}
        return 200, thsr_service.od_fare(o, d)

    # watcher 系列在 serverless 沒法跑（無背景執行緒、無共用記憶體）
    if path in ("/api/watch", "/api/events"):
        return 200, [] if path == "/api/events" else []

    if path == "/api/config":
        return 403, {"error": "Vercel 部署版的金鑰請在 Project Settings → Environment Variables 設定 TDX_CLIENT_ID / TDX_CLIENT_SECRET"}

    return 404, {"error": f"unknown endpoint: {path}"}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            status, payload = _route(u.path, qs)
            _json(self, status, payload)
        except Exception as e:
            traceback.print_exc()
            _json(self, 500, {"error": str(e)})

    def do_POST(self):
        # Vercel 部署版禁止改金鑰
        _json(self, 403, {"error": "Vercel 部署版不支援此操作；請改用本機版或在 Vercel Dashboard 設定環境變數"})

    def do_DELETE(self):
        _json(self, 200, {"ok": True})

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))
