import asyncio
import logging
from typing import Any, AsyncIterator

logger = logging.getLogger("orchestrator.event_bus")


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._heartbeat_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def stop(self) -> None:
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

    async def _heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            self.emit_heartbeat()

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
