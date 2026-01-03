import { useMemo } from "react";
import {
  DEFAULT_FEED_FILTERS,
  EVENT_TYPE_LABELS,
  FEED_FILTERS,
  FOLLOW_EVENT_LIMIT
} from "../lib/constants";
import type { FeedFilterId } from "../lib/constants";
import { formatDuration, parseTimestamp } from "../lib/format";
import { categorizeOpencodeType, readTaskId } from "../lib/opencode";
import { tryParseJson } from "../lib/jsonUtils";
import type { LiveEvent, Log, OpencodeEvent } from "../lib/types";

export function useActivityLogic(
  logs: Log[],
  agentLogs: Log[],
  opencodeEvents: OpencodeEvent[],
  feedFilters: Record<FeedFilterId, boolean>,
  feedFilter: string,
  followFeed: boolean,
  lastPollAt: number | null
) {
  const liveEvents = useMemo(() => {
    const normalize = (item: Log, kind: "system" | "agent"): LiveEvent => ({
      id: `${kind}-${item.id}`,
      ts: item.ts,
      task: item.task_id || "-",
      kind,
      category: kind,
      label: kind === "system" ? (item.level || "info") : (item.source || "agent"),
      message: item.message
    });
    const merged: LiveEvent[] = [
      ...logs.map((l) => normalize(l, "system")),
      ...agentLogs.map((l) => normalize(l, "agent")),
      ...opencodeEvents
        .filter((event) =>
          ![
            "message.part.updated",
            "message.updated",
            "response.output_text.delta",
            "content_block_delta"
          ].includes(event.type)
        )
        .map((event) => ({
          id: `opencode-${event.id}`,
          ts: event.ts,
          task: (() => {
            const parsed = tryParseJson(event.raw)?.value;
            if (!parsed || typeof parsed !== "object") return "-";
            return readTaskId(parsed) ?? "-";
          })(),
          kind: "opencode" as const,
          category: categorizeOpencodeType(event.type),
          label: event.type,
          message: event.raw
        }))
    ];
    const filtered = merged.filter((event) => feedFilters[event.category]);
    const toEpoch = (value: string) => {
      const date = parseTimestamp(value);
      if (!date || Number.isNaN(date.getTime())) return 0;
      return date.getTime();
    };
    const ordered = filtered.sort((a, b) => toEpoch(b.ts) - toEpoch(a.ts));
    if (!followFeed) return ordered;
    const opencode = ordered.filter((event) => event.kind === "opencode");
    const other = ordered.filter((event) => event.kind !== "opencode");
    const opencodeTail = opencode.slice(-FOLLOW_EVENT_LIMIT);
    const remaining = Math.max(0, FOLLOW_EVENT_LIMIT - opencodeTail.length);
    const otherTail = other.slice(-remaining);
    return [...opencodeTail, ...otherTail].sort((a, b) => toEpoch(b.ts) - toEpoch(a.ts));
  }, [logs, agentLogs, opencodeEvents, feedFilters, followFeed]);

  const filteredLiveEvents = useMemo(() => {
    const needle = feedFilter.trim().toLowerCase();
    if (!needle) return liveEvents;
    return liveEvents.filter((event) => {
      const label = event.kind === "opencode"
        ? (EVENT_TYPE_LABELS[event.label] || event.label)
        : event.label;
      const haystack = `${event.ts} ${event.task} ${event.kind} ${label} ${event.message}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [liveEvents, feedFilter]);

  const feedCounts = useMemo(() => {
    const counts = FEED_FILTERS.reduce((acc, filter) => {
      acc[filter.id] = 0;
      return acc;
    }, {} as Record<FeedFilterId, number>);

    counts.system += logs.length;
    counts.agent += agentLogs.length;

    opencodeEvents.forEach((event) => {
      if (
        event.type === "message.part.updated"
        || event.type === "message.updated"
        || event.type === "response.output_text.delta"
        || event.type === "content_block_delta"
      ) {
        return;
      }
      const category = categorizeOpencodeType(event.type);
      counts[category] += 1;
    });

    return counts;
  }, [logs, agentLogs, opencodeEvents]);

  const activitySummary = useMemo(() => {
    const now = Date.now();
    const ageFromIso = (value?: string | null) => {
      if (!value) return null;
      const date = parseTimestamp(value);
      if (!date || Number.isNaN(date.getTime())) return null;
      return Math.max(0, now - date.getTime());
    };
    const orchestratorAge = lastPollAt ? Math.max(0, now - lastPollAt) : null;
    const systemAge = ageFromIso(logs[0]?.ts ?? null);
    const agentAge = ageFromIso(agentLogs[0]?.ts ?? null);
    const opencodeAge = opencodeEvents.length
      ? ageFromIso(opencodeEvents[opencodeEvents.length - 1]?.ts ?? null)
      : null;
    const fmt = (ms: number | null) => (ms === null ? "—" : formatDuration(ms));
    return `Last update · Orchestrator ${fmt(orchestratorAge)} · System ${fmt(systemAge)} · Agent ${fmt(agentAge)} · OpenCode ${fmt(opencodeAge)}`;
  }, [agentLogs, logs, opencodeEvents, lastPollAt]);

  return { liveEvents, filteredLiveEvents, feedCounts, activitySummary };
}
