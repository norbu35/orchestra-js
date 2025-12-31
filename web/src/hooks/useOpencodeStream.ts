import { useEffect, useState, useCallback } from "react";

import { OPENCODE_EVENT_LIMIT } from "../lib/constants";
import type { OpencodeEvent } from "../lib/types";

export const useOpencodeStream = () => {
  const [events, setEvents] = useState<OpencodeEvent[]>([]);
  const [connected, setConnected] = useState(false);

  const clearEvents = useCallback(() => {
    setEvents([]);
  }, []);

  useEffect(() => {
    let source: EventSource | null = null;
    let reconnectTimer: number | null = null;
    let backoff = 500;
    const maxBackoff = 8000;
    let closed = false;
    let sequence = 0;

    const makeEventId = () => {
      if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
        return crypto.randomUUID();
      }
      return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    };

    const normalizeEvent = (raw: string, eventType?: string) => {
      let type = eventType || "message";
      let directory: string | null = null;
      let properties: Record<string, unknown> | null = null;
      let parsed: unknown = null;
      let normalized: Record<string, unknown> | null = null;

      try {
        parsed = JSON.parse(raw);
      } catch {
        parsed = null;
      }

      if (parsed && typeof parsed === "object") {
        const payload = (parsed as { payload?: Record<string, unknown> }).payload;
        const payloadType = payload?.type;
        if (typeof payloadType === "string") {
          type = payloadType;
          directory = (parsed as { directory?: string }).directory ?? null;
          properties = (payload?.properties as Record<string, unknown>) ?? null;
          normalized = {
            type,
            directory,
            properties,
            payload
          };
        } else {
          const parsedType = (parsed as { type?: string }).type;
          if (typeof parsedType === "string") {
            type = parsedType;
          }
          directory = (parsed as { directory?: string }).directory ?? null;
          properties = (parsed as { properties?: Record<string, unknown> }).properties ?? null;
          const rest = properties ?? (parsed as Record<string, unknown>);
          normalized = {
            type,
            directory,
            properties: rest
          };
        }
      }

      if (!normalized) {
        normalized = {
          type,
          properties: { data: raw }
        };
      }

      return {
        type,
        directory,
        properties,
        raw: JSON.stringify(normalized, null, 2)
      };
    };

    const pushEvent = (raw: string, eventType?: string) => {
      const normalized = normalizeEvent(raw, eventType);
      const seq = sequence++;
      setEvents((prev) => {
        const next = [
          ...prev,
          {
            id: makeEventId(),
            ts: new Date().toISOString(),
            seq,
            type: normalized.type,
            directory: normalized.directory,
            properties: normalized.properties,
            raw: normalized.raw
          }
        ];
        return next.slice(-OPENCODE_EVENT_LIMIT);
      });
    };

    const connect = () => {
      if (closed) return;
      source = new EventSource("/api/opencode/events");
      source.onopen = () => {
        backoff = 500;
        setConnected(true);
      };
      source.onmessage = (event) => {
        setConnected(true);
        pushEvent(event.data, "message");
      };
      source.onerror = () => {
        if (source) {
          source.close();
          source = null;
        }
        setConnected(false);
        if (reconnectTimer !== null || closed) return;
        reconnectTimer = window.setTimeout(() => {
          reconnectTimer = null;
          backoff = Math.min(maxBackoff, Math.round(backoff * 1.6));
          connect();
        }, backoff);
      };
    };

    connect();
    return () => {
      closed = true;
      if (source) source.close();
      setConnected(false);
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
    };
  }, []);

  return { events, connected, clearEvents };
};
