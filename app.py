"""台鐵座位即時系統 — 本機 HTTP 伺服器

執行：python app.py
然後瀏覽器打開 http://localhost:8765
"""

from __future__ import annotations

import json
import os
import sys
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import thsr_service
import tra_service
import watcher
from tdx_client import CONFIG_PATH, get_client, load_config

PORT = int(os.environ.get("PORT", "8787"))
STATIC_DIR = os.path.join(os.path.dirname(__file__), "public")


def _json_resp(handler: BaseHTTPRequestHandler, status: int, payload: Any):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _read_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or "0")
    if length == 0:
        return {}
    raw = handler.rfile.read(length)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {}


def _serve_static(handler: BaseHTTPRequestHandler, rel_path: str):
    if rel_path == "" or rel_path == "/":
        rel_path = "/index.html"
    fp = os.path.join(STATIC_DIR, rel_path.lstrip("/"))
    fp = os.path.normpath(fp)
    if not fp.startswith(STATIC_DIR) or not os.path.exists(fp):
        handler.send_response(404)
        handler.end_headers()
        handler.wfile.write(b"Not Found")
        return
    ext = os.path.splitext(fp)[1].lower()
    ctype = {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".ico": "image/x-icon",
    }.get(ext, "application/octet-stream")
    with open(fp, "rb") as f:
        data = f.read()
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _parse(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, urllib.parse.parse_qs(u.query)

    def do_GET(self):
        path, qs = self._parse()
        try:
            if not path.startswith("/api/"):
                _serve_static(self, path)
                return
            self._handle_api_get(path, qs)
        except Exception as e:
            traceback.print_exc()
            _json_resp(self, 500, {"error": str(e)})

    def do_POST(self):
        path, qs = self._parse()
        try:
            self._handle_api_post(path, qs)
        except Exception as e:
            traceback.print_exc()
            _json_resp(self, 500, {"error": str(e)})

    def do_DELETE(self):
        path, qs = self._parse()
        try:
            self._handle_api_delete(path, qs)
        except Exception as e:
            traceback.print_exc()
            _json_resp(self, 500, {"error": str(e)})

    # ---------- API routes ----------
    def _handle_api_get(self, path: str, qs: dict):
        if path == "/api/status":
            c = get_client()
            _json_resp(self, 200, {
                "has_credentials": c.has_credentials(),
                "config_path": CONFIG_PATH,
            })
            return

        if path == "/api/tra/stations":
            _json_resp(self, 200, tra_service.list_stations())
            return

        if path == "/api/stations/all":
            try:
                tra = tra_service.list_stations()
            except Exception as e:
                tra = []
            try:
                thsr = thsr_service.list_stations()
            except Exception as e:
                thsr = []
            _json_resp(self, 200, {"tra": tra, "thsr": thsr})
            return

        if path == "/api/tra/od":
            o = (qs.get("o") or [""])[0]
            d = (qs.get("d") or [""])[0]
            dt = (qs.get("date") or [None])[0]
            if not o or not d:
                _json_resp(self, 400, {"error": "缺少 o 或 d"})
                return
            _json_resp(self, 200, tra_service.od_timetable(o, d, dt))
            return

        if path == "/api/tra/liveboard":
            s = (qs.get("station") or [""])[0]
            if not s:
                _json_resp(self, 400, {"error": "缺少 station"})
                return
            _json_resp(self, 200, tra_service.station_liveboard(s))
            return

        if path == "/api/tra/delays":
            tn = (qs.get("train_no") or [None])[0]
            min_delay = int((qs.get("min_delay") or ["0"])[0] or 0)
            _json_resp(self, 200, tra_service.train_delays(
                train_no=tn, min_delay=min_delay))
            return

        if path == "/api/tra/shapes":
            _json_resp(self, 200, tra_service.list_shapes())
            return

        if path == "/api/tra/position":
            tn = (qs.get("train_no") or [""])[0]
            if not tn:
                _json_resp(self, 400, {"error": "缺少 train_no"})
                return
            _json_resp(self, 200, tra_service.train_current_position(tn) or {})
            return

        if path == "/api/tra/fare":
            o = (qs.get("o") or [""])[0]
            d = (qs.get("d") or [""])[0]
            if not o or not d:
                _json_resp(self, 400, {"error": "缺少 o 或 d"})
                return
            _json_resp(self, 200, tra_service.od_fare(o, d))
            return

        if path == "/api/tra/train":
            tn = (qs.get("train_no") or [""])[0]
            dt = (qs.get("date") or [None])[0]
            if not tn:
                _json_resp(self, 400, {"error": "缺少 train_no"})
                return
            _json_resp(self, 200, tra_service.train_detail(tn, dt))
            return

        if path == "/api/thsr/fare":
            o = (qs.get("o") or [""])[0]
            d = (qs.get("d") or [""])[0]
            if not o or not d:
                _json_resp(self, 400, {"error": "缺少 o 或 d"})
                return
            _json_resp(self, 200, thsr_service.od_fare(o, d))
            return

        if path == "/api/thsr/stations":
            _json_resp(self, 200, thsr_service.list_stations())
            return

        if path == "/api/thsr/seats":
            origin = (qs.get("origin") or [None])[0]
            _json_resp(self, 200, thsr_service.available_seats(origin=origin))
            return

        if path == "/api/watch":
            _json_resp(self, 200, watcher.get_engine().list_tasks())
            return

        if path == "/api/events":
            since_raw = (qs.get("since") or [None])[0]
            since = float(since_raw) if since_raw else None
            _json_resp(self, 200, watcher.get_engine().list_events(since=since))
            return

        _json_resp(self, 404, {"error": "unknown endpoint"})

    def _handle_api_post(self, path: str, qs: dict):
        body = _read_body(self)

        if path == "/api/config":
            cid = (body.get("tdx_client_id") or "").strip()
            csec = (body.get("tdx_client_secret") or "").strip()
            if not cid or not csec:
                _json_resp(self, 400, {"error": "需要 tdx_client_id 與 tdx_client_secret"})
                return
            cfg = load_config()
            cfg["tdx_client_id"] = cid
            cfg["tdx_client_secret"] = csec
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            # 重新建客戶端
            import tdx_client
            tdx_client._singleton = None  # type: ignore
            _json_resp(self, 200, {"ok": True})
            return

        if path == "/api/watch":
            kind = body.get("kind")
            params = body.get("params") or {}
            interval = int(body.get("interval_sec") or 60)
            if kind not in ("thsr_seat", "tra_train"):
                _json_resp(self, 400, {"error": "kind 必須是 thsr_seat 或 tra_train"})
                return
            tid = watcher.get_engine().add_task(kind, params, interval_sec=interval)
            _json_resp(self, 200, {"id": tid})
            return

        _json_resp(self, 404, {"error": "unknown endpoint"})

    def _handle_api_delete(self, path: str, qs: dict):
        if path.startswith("/api/watch/"):
            tid = path.split("/")[-1]
            watcher.get_engine().remove_task(tid)
            _json_resp(self, 200, {"ok": True})
            return
        _json_resp(self, 404, {"error": "unknown endpoint"})


def main():
    # 啟動 watcher
    watcher.get_engine()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"\n台鐵/高鐵座位即時系統已啟動")
    print(f"  瀏覽器打開：http://localhost:{PORT}")
    print(f"  按 Ctrl+C 離開\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在關閉…")
        server.shutdown()


if __name__ == "__main__":
    main()
