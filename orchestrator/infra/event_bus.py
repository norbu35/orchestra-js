import asyncio
from typing import Any, AsyncIterator

class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._subscribers.remove(queue)

    def publish(self, event_type: str, data: Any) -> None:
        message = {"type": event_type, "data": data}
        for queue in self._subscribers:
            queue.put_nowait(message)

    def emit_heartbeat(self) -> None:
        self.publish("heartbeat", {})
