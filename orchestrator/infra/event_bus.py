import asyncio
import json
import logging
from typing import Any, AsyncIterator, Set
from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger("orchestrator.event_bus")


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._websockets: Set[WebSocket] = set()
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._send_tasks: set[asyncio.Task[None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    async def start(self) -> None:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        if self._heartbeat_task and not self._heartbeat_task.done():
            return
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(), name="event_bus_heartbeat")

    async def stop(self) -> None:
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass
        for task in self._send_tasks:
            task.cancel()
        await asyncio.gather(*self._send_tasks, return_exceptions=True)

    async def _heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            self.emit_heartbeat()

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        """Subscribe using queue-based approach (legacy, for internal use)."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._subscribers.remove(queue)

    async def subscribe_websocket(self, websocket: WebSocket) -> None:
        """
        Subscribe using WebSocket connection.

        This method handles:
        - Adding websocket to the set of active connections
        - Sending events to this websocket
        - Handling disconnection
        """
        self._websockets.add(websocket)
        logger.debug("WebSocket client connected. Total connections: %s", len(self._websockets))

        try:
            await websocket.send_json({
                "type": "connected",
                "data": {"status": "connected"}
            })

            while True:
                try:
                    data = await asyncio.wait_for(websocket.receive_text(), timeout=30)
                    logger.debug(f"Received from WebSocket: {data}")
                except asyncio.TimeoutError:
                    try:
                        await websocket.send_json({"type": "ping"})
                    except Exception as e:
                        logger.debug(f"Failed to send ping: {e}")
                        break

        except WebSocketDisconnect:
            logger.debug("WebSocket client disconnected")
        except Exception as e:
            logger.error(f"WebSocket error: {e}")
        finally:
            self._websockets.discard(websocket)
            logger.debug("WebSocket client removed. Total connections: %s", len(self._websockets))

    def publish(self, event_type: str, data: Any) -> None:
        """
        Publish event to all subscribers (queues and WebSockets).

        This broadcasts to both internal queue subscribers
        and external WebSocket connections.
        """
        message = {"type": event_type, "data": data}
        loop = self._loop
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                logger.debug("EventBus.publish called without a running event loop; dropping event %s", event_type)
                return
            self._loop = loop

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None

        if running is loop:
            self._publish_now(message)
            return

        try:
            loop.call_soon_threadsafe(self._publish_now, message)
        except RuntimeError as exc:
            logger.debug("EventBus.publish failed to schedule event %s: %s", event_type, exc)

    def _publish_now(self, message: dict[str, Any]) -> None:
        for queue in self._subscribers:
            queue.put_nowait(message)

        if not self._websockets:
            return

        for websocket in list(self._websockets):
            task = asyncio.create_task(self._safe_send_json(websocket, message))
            self._send_tasks.add(task)
            task.add_done_callback(self._send_tasks.discard)

    async def _safe_send_json(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        """Safely send JSON to WebSocket, handling connection errors."""
        try:
            await websocket.send_json(message)
        except Exception as e:
            logger.debug(f"WebSocket send failed: {e}")
            self._websockets.discard(websocket)

    def emit_heartbeat(self) -> None:
        """Send heartbeat to all subscribers."""
        self.publish("heartbeat", {})

    def get_connection_count(self) -> int:
        """Get the number of active WebSocket connections."""
        return len(self._websockets)
