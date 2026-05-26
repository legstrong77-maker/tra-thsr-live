"""監控背景執行緒

支援兩種監控：
  1. THSR 高鐵餘票：當指定車次的 SeatStatus 從「已售完」變成「有座/部分有座」時觸發
     （這是合法路徑下唯一真正「位置釋出偵測」的功能）
  2. TRA 台鐵車次：當指定車次的誤點時間變化或抵達特定站時觸發

事件存在記憶體 ring buffer，前端輪詢拿。
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

import thsr_service
import tra_service


@dataclass
class WatchTask:
    id: str
    kind: str  # "thsr_seat" | "tra_train"
    params: dict
    interval_sec: int = 60
    last_snapshot: Any = None
    last_check_at: Optional[float] = None
    created_at: float = field(default_factory=time.time)


@dataclass
class Event:
    id: str
    task_id: str
    kind: str
    message: str
    payload: Any
    at: float = field(default_factory=time.time)


class WatcherEngine:
    def __init__(self):
        self._tasks: dict[str, WatchTask] = {}
        self._events: deque[Event] = deque(maxlen=200)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def add_task(self, kind: str, params: dict, interval_sec: int = 60) -> str:
        tid = uuid.uuid4().hex[:8]
        with self._lock:
            self._tasks[tid] = WatchTask(
                id=tid, kind=kind, params=params, interval_sec=interval_sec
            )
        return tid

    def remove_task(self, tid: str):
        with self._lock:
            self._tasks.pop(tid, None)

    def list_tasks(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": t.id,
                    "kind": t.kind,
                    "params": t.params,
                    "interval_sec": t.interval_sec,
                    "last_check_at": t.last_check_at,
                    "created_at": t.created_at,
                }
                for t in self._tasks.values()
            ]

    def list_events(self, since: Optional[float] = None) -> list[dict]:
        with self._lock:
            evts = list(self._events)
        if since is not None:
            evts = [e for e in evts if e.at > since]
        return [
            {
                "id": e.id,
                "task_id": e.task_id,
                "kind": e.kind,
                "message": e.message,
                "payload": e.payload,
                "at": e.at,
            }
            for e in evts
        ]

    def _emit(self, task: WatchTask, message: str, payload: Any):
        evt = Event(
            id=uuid.uuid4().hex[:8],
            task_id=task.id,
            kind=task.kind,
            message=message,
            payload=payload,
        )
        with self._lock:
            self._events.append(evt)

    def _check_thsr(self, task: WatchTask):
        train_no = task.params.get("train_no")
        origin = task.params.get("origin")
        data = thsr_service.available_seats(origin=origin)
        target = None
        for row in data:
            if row.get("train_no") == train_no:
                target = row
                break
        if target is None:
            return
        prev = task.last_snapshot
        task.last_snapshot = target
        if prev is None:
            return
        # 比對每個 car class 的狀態變化
        prev_map = {s["car_class"]: s["status_code"] for s in prev.get("seats", [])}
        for s in target.get("seats", []):
            old = prev_map.get(s["car_class"])
            new = s["status_code"]
            if old == 2 and new in (0, 1):
                self._emit(
                    task,
                    f"🎯 車次 {train_no} {s['car_class']} 從『已售完』釋出座位（{s['status']}）",
                    target,
                )
            elif old != new and old is not None:
                self._emit(
                    task,
                    f"車次 {train_no} {s['car_class']} 狀態變化：{old} → {new}",
                    target,
                )

    def _check_tra(self, task: WatchTask):
        train_no = task.params.get("train_no")
        rows = tra_service.train_delays(train_no=train_no)
        if not rows:
            return
        # 取最新一筆作為快照
        latest = rows[0]
        prev = task.last_snapshot
        task.last_snapshot = latest
        if prev is None:
            return
        old_delay = prev.get("delay_min") or 0
        new_delay = latest.get("delay_min") or 0
        if new_delay != old_delay:
            self._emit(
                task,
                f"⏰ 車次 {train_no} 誤點變化：{old_delay} → {new_delay} 分",
                latest,
            )
        if prev.get("station_id") != latest.get("station_id"):
            self._emit(
                task,
                f"🚆 車次 {train_no} 抵達 {latest.get('station')}",
                latest,
            )

    def _run(self):
        while not self._stop.is_set():
            now = time.time()
            with self._lock:
                tasks = list(self._tasks.values())
            for t in tasks:
                if t.last_check_at and (now - t.last_check_at) < t.interval_sec:
                    continue
                try:
                    if t.kind == "thsr_seat":
                        self._check_thsr(t)
                    elif t.kind == "tra_train":
                        self._check_tra(t)
                except Exception as e:
                    self._emit(t, f"⚠️ 監控錯誤：{e}", None)
                t.last_check_at = time.time()
            self._stop.wait(5)


_engine: Optional[WatcherEngine] = None


def get_engine() -> WatcherEngine:
    global _engine
    if _engine is None:
        _engine = WatcherEngine()
        _engine.start()
    return _engine
