import { useMemo } from "react";
import { PHASE_AGENT_LABELS, PHASE_ORDER } from "../lib/constants";
import { formatDuration, formatTitle, parseTimestamp } from "../lib/format";
import { extractSummary, tryParseJson } from "../lib/jsonUtils";
import type { Log, Task } from "../lib/types";

export function useTaskLogic(tasks: Task[], agentLogs: Log[], logs: Log[]) {
  const stats = useMemo(() => {
    const counts = tasks.reduce<Record<string, number>>((acc, t) => {
      acc[t.status] = (acc[t.status] || 0) + 1;
      return acc;
    }, {});
    return {
      total: tasks.length,
      pending: counts.pending || 0,
      running: counts.in_progress || 0,
      done: counts.done || 0,
      blocked: counts.blocked || 0,
      retry: counts.retry_scheduled || 0,
      stopped: counts.stopped || 0
    };
  }, [tasks]);

  const activeTaskCards = useMemo(() => {
    const toEpoch = (value: string) => {
      const date = parseTimestamp(value);
      if (!date || Number.isNaN(date.getTime())) return 0;
      return date.getTime();
    };
    const now = Date.now();
    const activeTasks = tasks.filter(
      (t) => t.status === "in_progress" || t.current_phase_status === "in_progress"
    );
    return activeTasks.map((task) => {
      const logsForTask = agentLogs
        .filter((log) => log.task_id === task.id)
        .sort((a, b) => toEpoch(b.ts) - toEpoch(a.ts));
      const significantLog = logsForTask.find((log) => {
        const summary = extractSummary(log.message);
        return summary.length >= 120;
      });
      const latestLog = logsForTask[0];
      const summaryLog = significantLog || latestLog;
      const summary = summaryLog ? extractSummary(summaryLog.message) : "No agent output yet.";
      const startedAt = logsForTask[logsForTask.length - 1]?.ts || "";
      const lastUpdatedAt = latestLog?.ts || "";
      const lastUpdateMs = lastUpdatedAt ? now - toEpoch(lastUpdatedAt) : null;
      const elapsedMs = startedAt ? now - toEpoch(startedAt) : null;
      const rawPhaseKey = task.current_phase || task.status;
      const phaseKey = rawPhaseKey === "mediate" ? "integrate" : rawPhaseKey;
      const phaseIndex = PHASE_ORDER.indexOf(phaseKey as (typeof PHASE_ORDER)[number]);
      const progress = phaseIndex >= 0 ? Math.round(((phaseIndex + 1) / PHASE_ORDER.length) * 100) : 0;
      const agentLabel = PHASE_AGENT_LABELS[phaseKey] || formatTitle(phaseKey || "agent");
      return {
        id: task.id,
        title: task.payload?.title || "Untitled",
        agent: agentLabel,
        phaseStatus: task.current_phase_status || task.status,
        summary,
        lastUpdatedAt,
        lastUpdatedAgo: lastUpdateMs !== null ? formatDuration(lastUpdateMs) : "",
        elapsed: elapsedMs !== null ? formatDuration(elapsedMs) : "",
        progress
      };
    });
  }, [tasks, agentLogs]);

  const blockedEventIdByTask = useMemo(() => {
    const map: Record<string, string> = {};
    const blockedEvents = new Set([
      "task.blocked",
      "worktree.merge.failed",
      "worktree.merge.preflight.failed",
      "phase.max_attempts_exceeded",
      "phase.failed"
    ]);
    for (const log of logs) {
      if (!log.task_id) continue;
      const parsed = tryParseJson(log.message)?.value;
      if (!parsed || typeof parsed !== "object") continue;
      const event = typeof (parsed as any).event === "string" ? (parsed as any).event : "";
      if (!event || !blockedEvents.has(event)) continue;
      if (!map[log.task_id]) {
        map[log.task_id] = `system-${log.id}`;
      }
    }
    return map;
  }, [logs]);

  return { stats, activeTaskCards, blockedEventIdByTask };
}
