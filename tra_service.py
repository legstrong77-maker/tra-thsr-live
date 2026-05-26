"""台鐵服務：時刻表、到離站動態、誤點

全部透過 TDX 官方 API。資料粒度限制：
- 時刻表：靜態，每 4 小時更新
- Liveboard 到離站動態：延遲約 2 分鐘
- 沒有座位剩餘數，沒有座位編號（台鐵未公開）
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from tdx_client import get_client


_STATION_CACHE: Optional[list[dict]] = None


def _multi_lang(v, prefer: str = "Zh_tw") -> str:
    """TDX v3 某些欄位是 {Zh_tw, En} dict，但有些直接是字串。統一回字串。"""
    if not v:
        return ""
    if isinstance(v, dict):
        return v.get(prefer) or v.get("En") or ""
    return str(v)


def _extract_list(data) -> list:
    """TDX v3 結構不一，逐步嘗試常見鍵名。"""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("TrainTimetables", "Stations", "StationLiveBoards",
                 "TrainLiveBoards", "ODTrainTimetable", "data", "Data"):
            if k in data and isinstance(data[k], list):
                return data[k]
    return []


def list_stations() -> list[dict]:
    """全台鐵車站清單，含 StationID / StationName / 經緯度。"""
    global _STATION_CACHE
    if _STATION_CACHE is None:
        data = get_client().get("/Rail/TRA/Station")
        items = _extract_list(data)
        out = []
        for s in items:
            if not s.get("StationID"):
                continue
            pos = s.get("StationPosition") or {}
            out.append({
                "id": s.get("StationID"),
                "name_zh": (s.get("StationName") or {}).get("Zh_tw"),
                "name_en": (s.get("StationName") or {}).get("En"),
                "lon": pos.get("PositionLon"),
                "lat": pos.get("PositionLat"),
                "system": "TRA",
            })
        _STATION_CACHE = out
    return _STATION_CACHE


_VARIANT_MAP = str.maketrans({
    "台": "臺",  # 常見：台北 → 臺北、台中 → 臺中、台南 → 臺南
    "回": "迴",  # 偶見異體
})


def _normalize(s: str) -> str:
    return s.translate(_VARIANT_MAP) if s else s


def find_station_id(query: str) -> Optional[str]:
    """允許用中文站名（含「台/臺」異體字）或 ID 找到 StationID。"""
    if not query:
        return None
    q = query.strip()
    if q.isdigit():
        return q
    q_norm = _normalize(q)
    stations = list_stations()
    for s in stations:
        if _normalize(s["name_zh"] or "") == q_norm or (s["name_en"] or "") == q:
            return s["id"]
    q_lower = q.lower()
    for s in stations:
        if q_norm in _normalize(s["name_zh"] or "") or q_lower in (s["name_en"] or "").lower():
            return s["id"]
    return None


def _require_station_id(query: str, label: str) -> str:
    sid = find_station_id(query)
    if not sid:
        raise ValueError(f"找不到車站「{query}」（{label}），請確認站名拼字")
    return sid


def od_timetable(origin: str, destination: str, train_date: Optional[str] = None) -> list[dict]:
    """OD 區間時刻表（含車次、車種、發車/到達時間）。

    train_date 格式 YYYY-MM-DD，省略則用今天。
    """
    o_id = _require_station_id(origin, "起站")
    d_id = _require_station_id(destination, "訖站")
    if train_date is None:
        train_date = date.today().isoformat()
    path = f"/Rail/TRA/DailyTrainTimetable/OD/{o_id}/to/{d_id}/{train_date}"
    data = get_client().get(path)
    rows = _extract_list(data)
    out = []
    for r in rows:
        ti = r.get("TrainInfo", {})
        stops = r.get("StopTimes") or []
        origin_stop = next((s for s in stops if s.get("StationID") == o_id), {})
        dest_stop = next((s for s in stops if s.get("StationID") == d_id), {})
        out.append(
            {
                "train_no": ti.get("TrainNo"),
                "train_type": (ti.get("TrainTypeName") or {}).get("Zh_tw"),
                "direction": ti.get("Direction"),
                "start_station": (ti.get("StartingStationName") or {}).get("Zh_tw"),
                "end_station": (ti.get("EndingStationName") or {}).get("Zh_tw"),
                "depart": origin_stop.get("DepartureTime") or origin_stop.get("ArrivalTime"),
                "arrive": dest_stop.get("ArrivalTime") or dest_stop.get("DepartureTime"),
                "note": _multi_lang(ti.get("Note")) or ti.get("TripHeadSign"),
            }
        )
    return out


def station_liveboard(station: str) -> list[dict]:
    """單一車站的即時到離站動態（延遲約 2 分鐘）。"""
    sid = _require_station_id(station, "車站")
    path = f"/Rail/TRA/StationLiveBoard/Station/{sid}"
    data = get_client().get(path)
    rows = _extract_list(data)
    out = []
    for r in rows:
        out.append(
            {
                "train_no": r.get("TrainNo"),
                "train_type": (r.get("TrainTypeName") or {}).get("Zh_tw"),
                "ending": (r.get("EndingStationName") or {}).get("Zh_tw"),
                "scheduled": r.get("ScheduledArrivalTime") or r.get("ScheduledDepartureTime"),
                "delay_min": r.get("DelayTime"),
                "platform": r.get("Platform"),
                "running_status": r.get("RunningStatus"),
                "update": r.get("UpdateTime") or r.get("SrcUpdateTime"),
            }
        )
    return out


_TRA_TRAIN_TYPE_MAP = {
    "1": "太魯閣", "2": "普悠瑪", "3": "自強", "4": "莒光", "5": "復興",
    "6": "區間", "7": "普快", "10": "區間快", "11": "新自強",
}
_TRA_FARE_CLASS_MAP = {1: "全票", 2: "兒童", 3: "敬老", 4: "愛心", 5: "團體", 6: "電子票證"}
_TRA_TICKET_TYPE_MAP = {1: "單程", 2: "去回", 3: "團體", 4: "公務"}


def od_fare(origin: str, destination: str) -> list[dict]:
    """OD 區間票價（依車種：自強、莒光、復興、區間…）。"""
    o_id = _require_station_id(origin, "起站")
    d_id = _require_station_id(destination, "訖站")
    path = f"/Rail/TRA/ODFare/{o_id}/to/{d_id}"
    data = get_client().get_cached(path, ttl=3600)
    rows = data.get("ODFares") if isinstance(data, dict) else None
    if not rows:
        rows = _extract_list(data)
    out = []
    seen = set()  # 同車種 + 距離可能重覆，去重
    for r in rows:
        tt_code = str(r.get("TrainType") or r.get("TrainTypeCode") or "")
        train_type = _TRA_TRAIN_TYPE_MAP.get(tt_code, _multi_lang(r.get("TrainType")) or tt_code)
        key = (train_type, r.get("TravelDistance"))
        if key in seen:
            continue
        seen.add(key)
        fares_raw = r.get("Fares") or []
        fares = []
        for f in fares_raw:
            fares.append({
                "ticket_type": _TRA_TICKET_TYPE_MAP.get(f.get("TicketType"), ""),
                "fare_class": _TRA_FARE_CLASS_MAP.get(f.get("FareClass"), ""),
                "price": f.get("Price"),
            })
        out.append({
            "train_type": train_type,
            "distance_km": r.get("TravelDistance"),
            "direction": r.get("Direction"),
            "fares": fares,
        })
    return out


def train_detail(train_no: str, train_date: Optional[str] = None) -> dict:
    """單一車次的完整停靠站時刻表。"""
    if train_date is None:
        train_date = date.today().isoformat()
    path = f"/Rail/TRA/DailyTrainTimetable/TrainDates/{train_date}/TrainNo/{train_no}"
    try:
        data = get_client().get_cached(path, ttl=600)
    except Exception:
        # 部分 endpoint 命名不同，fallback
        path = f"/Rail/TRA/DailyTrainTimetable/Today/TrainNo/{train_no}"
        data = get_client().get_cached(path, ttl=600)
    rows = _extract_list(data)
    if not rows:
        return {"train_no": train_no, "stops": []}
    r = rows[0]
    ti = r.get("TrainInfo", {})
    stops = []
    for s in r.get("StopTimes") or []:
        stops.append({
            "seq": s.get("StopSequence"),
            "station_id": s.get("StationID"),
            "station": _multi_lang(s.get("StationName")),
            "arrive": s.get("ArrivalTime"),
            "depart": s.get("DepartureTime"),
        })
    return {
        "train_no": ti.get("TrainNo") or train_no,
        "train_type": _multi_lang(ti.get("TrainTypeName")),
        "direction": ti.get("Direction"),
        "head_sign": ti.get("TripHeadSign"),
        "start_station": _multi_lang(ti.get("StartingStationName")),
        "end_station": _multi_lang(ti.get("EndingStationName")),
        "note": _multi_lang(ti.get("Note")),
        "stops": stops,
    }


def _parse_wkt_linestring(wkt: str) -> list[list[float]]:
    """LINESTRING (lon lat, lon lat, ...) → [[lat, lon], ...]"""
    if not wkt or "LINESTRING" not in wkt:
        return []
    inside = wkt[wkt.index("(") + 1 : wkt.rindex(")")]
    out = []
    for pair in inside.split(","):
        parts = pair.strip().split()
        if len(parts) >= 2:
            try:
                lon, lat = float(parts[0]), float(parts[1])
                out.append([lat, lon])
            except ValueError:
                pass
    return out


_SHAPES_CACHE: Optional[list[dict]] = None


def list_shapes() -> list[dict]:
    """所有台鐵路線形狀。每線回 {line_no, name, coords=[[lat,lon],...]}。"""
    global _SHAPES_CACHE
    if _SHAPES_CACHE is None:
        data = get_client().get_cached("/Rail/TRA/Shape", ttl=86400)
        shapes = data.get("Shapes", []) if isinstance(data, dict) else []
        out = []
        for s in shapes:
            coords = _parse_wkt_linestring(s.get("Geometry") or "")
            if not coords:
                continue
            out.append({
                "line_no": s.get("LineNo"),
                "line_id": s.get("LineID"),
                "name": _multi_lang(s.get("LineName")) or s.get("LineNo"),
                "coords": coords,
            })
        _SHAPES_CACHE = out
    return _SHAPES_CACHE


def train_delays(train_no: Optional[str] = None, min_delay: int = 0) -> list[dict]:
    """全網或單一車次的誤點資訊。min_delay > 0 時只回延誤達到此分鐘數的車次。"""
    path = "/Rail/TRA/TrainLiveBoard"
    if train_no:
        path = f"/Rail/TRA/TrainLiveBoard/TrainNo/{train_no}"
    data = get_client().get(path)
    rows = _extract_list(data)
    out = []
    for r in rows:
        dm = r.get("DelayTime") or 0
        if min_delay and dm < min_delay:
            continue
        out.append(
            {
                "train_no": r.get("TrainNo"),
                "station_id": r.get("StationID"),
                "station": _multi_lang(r.get("StationName")),
                "delay_min": dm,
                "train_status": r.get("TrainStationStatus"),
                "update": r.get("UpdateTime"),
            }
        )
    # 依誤點分鐘倒序
    out.sort(key=lambda x: x.get("delay_min") or 0, reverse=True)
    return out


def train_current_position(train_no: str) -> Optional[dict]:
    """單一車次目前停靠站 + 經緯度 + 誤點。回 None 表示無資料。"""
    rows = train_delays(train_no=train_no)
    if not rows:
        return None
    r = rows[0]
    sid = r.get("station_id")
    if sid:
        for s in list_stations():
            if s["id"] == sid:
                r["lat"] = s.get("lat")
                r["lon"] = s.get("lon")
                break
    return r
