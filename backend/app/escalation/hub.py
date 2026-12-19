"""In-memory async WebSocket hub broadcasting live warm handoffs to `/ws/supervisor`."""
from __future__ import annotations

import asyncio
from typing import Any


class SupervisorHub:
    def __init__(self) -> None:
        self._connections: set[Any] = set()
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(self, ws: Any) -> None:
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: Any) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> int:
        message = {"type": event_type, "payload": payload}
        async with self._lock:
            targets = list(self._connections)
        delivered = 0
        dead: list[Any] = []
        for ws in targets:
            try:
                await ws.send_json(message)
                delivered += 1
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)
        return delivered


supervisor_hub = SupervisorHub()
