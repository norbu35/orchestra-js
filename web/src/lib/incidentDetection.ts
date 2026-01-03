import type { Incident, AlertRule, Log, OpencodeEvent, Task, GlobalSearchResult } from "./types";
import { tryParseJson } from "./jsonUtils";
import { readTaskId } from "./opencode";

export const detectIncidents = (
  logs: Log[],
  agentLogs: Log[],
  opencodeEvents: OpencodeEvent[]
): Incident[] => {
  const incidents: Incident[] = [];
  const incidentId = () => `incident-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;

  for (const log of logs) {
    const level = (log.level || "").toLowerCase();
    if (level === "error") {
      const parsed = tryParseJson(log.message)?.value;
      if (parsed && typeof parsed === "object") {
        const message = typeof parsed.message === "string" ? parsed.message : "System error occurred";
        const event = typeof parsed.event === "string" ? parsed.event : "error";

        if (event.includes("repair")) {
          incidents.push({
            id: incidentId(),
            ts: log.ts,
            type: "repair",
            severity: "high",
            taskId: log.task_id || null,
            source: "system",
            message: message,
            details: parsed,
            relatedEventIds: [log.id.toString()],
            acknowledged: false
          });
        } else {
          incidents.push({
            id: incidentId(),
            ts: log.ts,
            type: "error",
            severity: level === "error" ? "high" : "medium",
            taskId: log.task_id || null,
            source: "system",
            message: message,
            details: parsed,
            relatedEventIds: [log.id.toString()],
            acknowledged: false
          });
        }
      }
    }

    if (level === "warn" && log.message.toLowerCase().includes("timeout")) {
      incidents.push({
        id: incidentId(),
        ts: log.ts,
        type: "timeout",
        severity: "high",
        taskId: log.task_id || null,
        source: "system",
        message: "Operation timeout detected",
        details: { message: log.message },
        relatedEventIds: [log.id.toString()],
        acknowledged: false
      });
    }
  }

  for (const log of agentLogs) {
    const parsed = tryParseJson(log.message)?.value;
    if (!parsed || typeof parsed !== "object") continue;

    const error = typeof parsed.error === "string" ? parsed.error : null;
    const timedOut = Boolean(parsed.timed_out);

    if (error || timedOut) {
      const message = error || "Agent operation timed out";
      const taskId = log.task_id || (parsed.agent ? readTaskId(parsed) : null);

      incidents.push({
        id: incidentId(),
        ts: log.ts,
        type: timedOut ? "timeout" : "error",
        severity: "high",
        taskId: taskId,
        source: "agent",
        message: message,
        details: parsed,
        relatedEventIds: [log.id.toString()],
        acknowledged: false
      });
    }
  }

  for (const event of opencodeEvents) {
    const parsed = tryParseJson(event.raw)?.value;
    if (!parsed || typeof parsed !== "object") continue;

    const error = typeof parsed.error === "string" ? parsed.error : null;
    const type = typeof parsed.type === "string" ? parsed.type : "";
    const taskId = readTaskId(parsed);

    if (error || type.includes("error")) {
      incidents.push({
        id: incidentId(),
        ts: event.ts,
        type: "error",
        severity: "medium",
        taskId: taskId || null,
        source: "opencode",
        message: error || `OpenCode error: ${type}`,
        details: parsed,
        relatedEventIds: [event.id],
        acknowledged: false
      });
    }
  }

  return incidents;
};

export const checkAlertRules = (
  rules: AlertRule[],
  logs: Log[],
  agentLogs: Log[],
  tasks: Task[]
): string[] => {
  const alerts: string[] = [];
  const now = Date.now();

  for (const rule of rules) {
    if (!rule.enabled) continue;

    switch (rule.condition) {
      case "error_count": {
        const timeWindow = rule.timeWindow || 30000;
        const cutoff = new Date(now - timeWindow).toISOString();

        const recentErrors = [
          ...logs.filter(l => l.ts >= cutoff && (l.level || "").toLowerCase() === "error"),
          ...agentLogs.filter(l => {
            const parsed = tryParseJson(l.message)?.value;
            return l.ts >= cutoff && (parsed?.error || parsed?.timed_out);
          })
        ];

        if (recentErrors.length >= rule.threshold) {
          alerts.push(`${rule.name}: ${recentErrors.length} errors in ${timeWindow / 1000}s`);
        }
        break;
      }

      case "blocked_time": {
        for (const task of tasks) {
          if (task.status === "blocked" && task.blocked_reason) {
            const blockedDuration = now - new Date(task.updated_at || task.ts || new Date().toISOString()).getTime();
            if (blockedDuration >= rule.threshold) {
              alerts.push(`${rule.name}: Task ${task.id} blocked for ${Math.floor(blockedDuration / 60000)}m`);
            }
          }
        }
        break;
      }

      case "retry_count": {
        const retryTasks = tasks.filter(t => t.status === "retry_scheduled");
        if (retryTasks.length >= rule.threshold) {
          alerts.push(`${rule.name}: ${retryTasks.length} tasks scheduled for retry`);
        }
        break;
      }

      case "token_usage": {
        let totalTokens = 0;
        for (const log of agentLogs) {
          const parsed = tryParseJson(log.message)?.value;
          if (!parsed || typeof parsed !== "object") continue;
          const response = (parsed.response && typeof parsed.response === "object")
            ? (parsed.response as Record<string, unknown>)
            : null;
          const tokens = response?.info && typeof response.info === "object"
            ? (response.info as Record<string, unknown>).tokens
            : null;
          if (tokens && typeof tokens === "object") {
            const input = (tokens as Record<string, unknown>).input ?? 0;
            const output = (tokens as Record<string, unknown>).output ?? 0;
            totalTokens += Number(input) + Number(output);
          }
        }

        if (totalTokens >= rule.threshold) {
          alerts.push(`${rule.name}: ${totalTokens.toLocaleString()} tokens used`);
        }
        break;
      }
    }
  }

  return alerts;
};

export const performGlobalSearch = (
  query: string,
  logs: Log[],
  agentLogs: Log[],
  opencodeEvents: OpencodeEvent[],
  maxResults = 200
): GlobalSearchResult[] => {
  if (!query.trim()) return [];

  const needle = query.toLowerCase();
  const results: GlobalSearchResult[] = [];

  for (const log of logs) {
    const haystack = `${log.ts} ${log.task_id || ""} ${log.level || ""} ${log.message}`.toLowerCase();
    if (haystack.includes(needle)) {
      results.push({
        id: `system-${log.id}`,
        ts: log.ts,
        source: "system",
        taskId: log.task_id || null,
        type: log.level || "info",
        message: log.message
      });
    }
  }

  for (const log of agentLogs) {
    const haystack = `${log.ts} ${log.task_id || ""} ${log.source || ""} ${log.message}`.toLowerCase();
    if (haystack.includes(needle)) {
      results.push({
        id: `agent-${log.id}`,
        ts: log.ts,
        source: "agent",
        taskId: log.task_id || null,
        type: log.source || "agent",
        message: log.message
      });
    }
  }

  for (const event of opencodeEvents) {
    const haystack = `${event.ts} ${event.type} ${event.raw}`.toLowerCase();
    if (haystack.includes(needle)) {
      const parsed = tryParseJson(event.raw)?.value;
      const taskId = parsed && typeof parsed === "object" ? readTaskId(parsed) : null;
      results.push({
        id: `opencode-${event.id}`,
        ts: event.ts,
        source: "opencode",
        taskId: taskId,
        type: event.type,
        message: event.raw
      });
    }
  }

  return results
    .sort((a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime())
    .slice(0, maxResults);
};

export const buildTaskTimeline = (
  taskId: string,
  logs: Log[],
  agentLogs: Log[],
  opencodeEvents: OpencodeEvent[]
): Array<{
  id: string;
  ts: string;
  taskId: string;
  phase: string;
  type: "phase_start" | "phase_end" | "error" | "warning" | "agent_call" | "tool_exec";
  agent?: string;
  message?: string;
  duration?: number;
}> => {
  const events: Array<{
    id: string;
    ts: string;
    taskId: string;
    phase: string;
    type: "phase_start" | "phase_end" | "error" | "warning" | "agent_call" | "tool_exec";
    agent?: string;
    message?: string;
    duration?: number;
  }> = [];

  for (const log of logs.filter(l => l.task_id === taskId)) {
    const parsed = tryParseJson(log.message)?.value;
    if (!parsed || typeof parsed !== "object") continue;

    const event = typeof parsed.event === "string" ? parsed.event : "";
    const phase = typeof parsed.phase === "string" ? parsed.phase : "";
    const level = (log.level || "").toLowerCase();

    if (level === "error") {
      events.push({
        id: `system-error-${log.id}`,
        ts: log.ts,
        taskId,
        phase: phase || "system",
        type: "error",
        message: typeof parsed.message === "string" ? parsed.message : "System error"
      });
    }

    if (level === "warn") {
      events.push({
        id: `system-warn-${log.id}`,
        ts: log.ts,
        taskId,
        phase: phase || "system",
        type: "warning",
        message: typeof parsed.message === "string" ? parsed.message : "System warning"
      });
    }

    if (event.includes("phase") || event.includes("start")) {
      events.push({
        id: `phase-start-${log.id}`,
        ts: log.ts,
        taskId,
        phase: phase || "general",
        type: "phase_start",
        message: event
      });
    }
  }

  for (const log of agentLogs.filter(l => l.task_id === taskId)) {
    const parsed = tryParseJson(log.message)?.value;
    if (!parsed || typeof parsed !== "object") continue;

    const agent = typeof parsed.agent === "string" ? parsed.agent : log.source;
    const error = typeof parsed.error === "string" ? parsed.error : null;
    const timedOut = Boolean(parsed.timed_out);

    events.push({
      id: `agent-${log.id}`,
      ts: log.ts,
      taskId,
      phase: agent || "agent",
      type: "agent_call",
      agent,
      message: error || "Agent called"
    });

    if (error || timedOut) {
      events.push({
        id: `agent-error-${log.id}`,
        ts: log.ts,
        taskId,
        phase: agent || "agent",
        type: "error",
        agent,
        message: error || "Agent timeout"
      });
    }
  }

  return events.sort((a, b) => new Date(a.ts).getTime() - new Date(b.ts).getTime());
};
