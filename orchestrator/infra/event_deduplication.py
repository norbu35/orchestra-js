"""Deduplication utilities for log events."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable
import hashlib


@dataclass
class EventFingerprint:
    """Fingerprint for identifying duplicate events."""
    hash: str
    first_seen: datetime
    count: int = 1


class EventDeduplicator:
    """
    Deduplicate log events based on content and timing.

    This helps reduce noise from repeated error messages and
    improves query performance by avoiding duplicate log entries.
    """

    def __init__(self, dedup_window_seconds: int = 60):
        """
        Initialize deduplicator.

        Args:
            dedup_window_seconds: Time window in seconds to consider events as duplicates (default: 60)
        """
        self.dedup_window = dedup_window_seconds
        self._events: dict[str, EventFingerprint] = {}
        self._clean_interval = 300  # Clean every 5 minutes
        self._last_clean = datetime.now()

    def _generate_hash(self, event: dict[str, Any]) -> str:
        """
        Generate a hash for event deduplication.

        Creates a hash based on relevant fields that identify duplicate events.
        """
        hash_parts = [
            str(event.get("type", "")),
            str(event.get("event", "")),
            str(event.get("level", "")),
            str(event.get("task_id", "")),
            str(event.get("phase", "")),
        ]

        hash_input = "|".join(hash_parts)
        return hashlib.sha256(hash_input.encode()).hexdigest()

    def _clean_old_events(self) -> None:
        """Remove events older than the deduplication window."""
        now = datetime.now()
        cutoff = now - timedelta(seconds=self.dedup_window)

        old_hashes = [
            hash_key
            for hash_key, fp in self._events.items()
            if fp.first_seen < cutoff
        ]

        for hash_key in old_hashes:
            del self._events[hash_key]

    def is_duplicate(self, event: dict[str, Any]) -> bool:
        """
        Check if an event is a duplicate.

        Args:
            event: Event to check

        Returns:
            True if event is a duplicate within the time window, False otherwise
        """
        now = datetime.now()

        if now - self._last_clean > timedelta(seconds=self._clean_interval):
            self._clean_old_events()
            self._last_clean = now

        event_hash = self._generate_hash(event)

        if event_hash in self._events:
            fp = self._events[event_hash]
            fp.count += 1
            fp.first_seen = now  # Update to most recent
            return True

        self._events[event_hash] = EventFingerprint(
            hash=event_hash,
            first_seen=now,
            count=1,
        )
        return False

    def get_stats(self) -> dict[str, Any]:
        """
        Get deduplication statistics.

        Returns:
            Dictionary with deduplication metrics
        """
        total_seen = sum(fp.count for fp in self._events.values())
        total_unique = len(self._events)

        return {
            "unique_events": total_unique,
            "total_seen": total_seen,
            "duplicates_prevented": total_seen - total_unique,
            "dedup_window_seconds": self.dedup_window,
            "current_events_in_window": len(self._events),
        }

    def clear(self) -> None:
        """Clear all deduplication state."""
        self._events.clear()


# Global deduplicator instance
_global_deduplicator: EventDeduplicator | None = None


def get_deduplicator(dedup_window_seconds: int = 60) -> EventDeduplicator:
    """
    Get or create the global event deduplicator.

    Args:
        dedup_window_seconds: Time window for deduplication

    Returns:
        Global EventDeduplicator instance
    """
    global _global_deduplicator
    if _global_deduplicator is None:
        _global_deduplicator = EventDeduplicator(dedup_window_seconds)
    return _global_deduplicator


def check_and_log_event(
    event: dict[str, Any],
    log_func: Callable[[dict[str, Any]], None],
    deduplicator: EventDeduplicator | None = None,
) -> bool:
    """
    Check for duplicates and log event if not duplicate.

    Args:
        event: Event to log
        log_func: Logging function to call
        deduplicator: Optional deduplicator instance (uses global if None)

    Returns:
        True if event was logged, False if it was a duplicate
    """
    if deduplicator is None:
        deduplicator = get_deduplicator()

    if deduplicator.is_duplicate(event):
        return False

    log_func(event)
    return True
