"""高鐵服務：對號座剩餘位數即時查詢

唯一一個「真的有座位數」的合法 API（TDX 官方）。
更新頻率：當日每 10 分鐘；後續 27 日每日三次（10/16/22 時）。
"""

from __future__ import annotations

from typing import Optional

from tdx_client import get_client


_STATION_CACHE: Optional[list[dict]] = None


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("Stations", "AvailableSeats", "data", "Data"):
            if k in data and isinstance(data[k], list):
                return data[k]
    return []


def list_stations() -> list[dict]:
    global _STATION_CACHE
    if _STATION_CACHE is None:
        data = get_client().get("/Rail/THSR/Station", version="v2")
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
                "system": "THSR",
            })
        _STATION_CACHE = out
    return _STATION_CACHE


_VARIANT_MAP = str.maketrans({"台": "臺"})


def _normalize(s: str) -> str:
    return s.translate(_VARIANT_MAP) if s else s


def find_station_id(query: str) -> Optional[str]:
    if not query:
        return None
    q = query.strip()
    q_norm = _normalize(q)
    stations = list_stations()
    for s in stations:
        if s["id"] == q or _normalize(s["name_zh"] or "") == q_norm or (s["name_en"] or "") == q:
            return s["id"]
    q_lower = q.lower()
    for s in stations:
        if q_norm in _normalize(s["name_zh"] or "") or q_lower in (s["name_en"] or "").lower():
            return s["id"]
    return None


_TICKET_TYPE_MAP = {1: "成人", 2: "兒童", 3: "敬老", 4: "愛心", 5: "愛心陪伴", 6: "團體", 8: "團體", 9: "自由座"}
_CAR_CLASS_MAP = {1: "商務艙", 9: "標準艙", 10: "自由座"}
_FARE_CLASS_MAP = {1: "標準", 9: "自由"}


def od_fare(origin: str, destination: str) -> list[dict]:
    """高鐵 OD 區間票價（含標準/商務/自由座、成人/兒童/敬老等）。"""
    o_id = find_station_id(origin) or origin
    d_id = find_station_id(destination) or destination
    path = f"/Rail/THSR/ODFare/{o_id}/to/{d_id}"
    data = get_client().get_cached(path, version="v2", ttl=3600)
    rows = _extract_list(data)
    out = []
    for r in rows:
        fares_raw = r.get("Fares") or []
        fares = []
        for f in fares_raw:
            tt = f.get("TicketType")
            cc = f.get("CarClass")
            fc = f.get("FareClass")
            fares.append({
                "ticket_type": _TICKET_TYPE_MAP.get(tt, str(tt) if tt else "—"),
                "fare_class": _FARE_CLASS_MAP.get(fc, str(fc) if fc else ""),
                "car_class": _CAR_CLASS_MAP.get(cc, str(cc) if cc else ""),
                "price": f.get("Price"),
            })
        out.append({
            "origin": (r.get("OriginStationName") or {}).get("Zh_tw"),
            "destination": (r.get("DestinationStationName") or {}).get("Zh_tw"),
            "direction": r.get("Direction"),
            "fares": fares,
        })
    return out


def available_seats(origin: Optional[str] = None) -> list[dict]:
    """高鐵剩餘座位狀態（對號座 / 自由座）。

    回傳每班車在指定起站的剩餘狀態，狀態值含義：
      0/有座, 1/部分有座, 2/已售完, 3/尚未發售
    若提供 origin，只回傳該起站的資料。
    """
    if origin:
        sid = find_station_id(origin) or origin
        path = f"/Rail/THSR/AvailableSeatStatusList/{sid}"
    else:
        path = "/Rail/THSR/AvailableSeatStatusList"
    data = get_client().get(path, version="v2")
    rows = _extract_list(data)

    # v2 狀態碼（字串）：O=有座, L=少量, 1=限量, 2=售完, 0=未發售, X=未發售
    status_map = {
        "O": ("有座", 0),
        "L": ("少量", 1),
        "1": ("限量", 1),
        "2": ("已售完", 2),
        "0": ("未發售", 3),
        "X": ("未發售", 3),
        "": ("無資料", -1),
    }

    def conv(code):
        name, num = status_map.get(str(code), (str(code), -1))
        return name, num

    out = []
    for r in rows:
        # 取「往終點站」這筆作為主要座位狀態（最常見的可用資料）
        stops = r.get("StopStations") or []
        target_stop = stops[-1] if stops else {}
        std_name, std_code = conv(target_stop.get("StandardSeatStatus"))
        biz_name, biz_code = conv(target_stop.get("BusinessSeatStatus"))
        seats_summary = [
            {"car_class": "標準", "status_code": std_code, "status": std_name},
            {"car_class": "商務", "status_code": biz_code, "status": biz_name},
        ]
        out.append(
            {
                "train_no": r.get("TrainNo"),
                "station_id": r.get("StationID"),
                "station": (r.get("StationName") or {}).get("Zh_tw"),
                "depart": r.get("DepartureTime"),
                "ending": (r.get("EndingStationName") or {}).get("Zh_tw"),
                "seats": seats_summary,
                "update": r.get("SrcUpdateTime") or data.get("UpdateTime"),
            }
        )
    return out
