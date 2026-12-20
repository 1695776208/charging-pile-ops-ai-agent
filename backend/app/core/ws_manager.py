from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class AgentWebSocketManager:
    """Section 5.4 WebSocket progress broadcaster:
    {"task_id": "T001", "node": "report_generation", "status": "running", "message": "...", "progress": 45}
    """

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)

    async def connect(self, task_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[task_id].add(websocket)
        # Replay recent progress messages so late subscribers see live state immediately
        for event in self._history.get(task_id, [])[-15:]:
            try:
                await websocket.send_json(event)
            except Exception:
                break

    def disconnect(self, task_id: str, websocket: WebSocket) -> None:
        self._connections[task_id].discard(websocket)
        if not self._connections[task_id]:
            self._connections.pop(task_id, None)

    async def broadcast(
        self,
        task_id: str,
        node: str,
        status: str,
        message: str,
        progress: int,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "task_id": task_id,
            "node": node,
            "status": status,
            "message": message,
            "progress": max(0, min(100, int(progress))),
        }
        if extra:
            payload["extra"] = extra

        self._history[task_id].append(payload)
        if len(self._history[task_id]) > 50:
            self._history[task_id] = self._history[task_id][-50:]

        dead: list[WebSocket] = []
        for ws in list(self._connections.get(task_id, [])):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(task_id, ws)
        return payload

    def get_history(self, task_id: str) -> list[dict[str, Any]]:
        return list(self._history.get(task_id, []))


ws_manager = AgentWebSocketManager()
