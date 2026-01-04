import type { Incident, AlertRule, Log, OpencodeEvent, Task, GlobalSearchResult, TaskTimelineEvent } from "./types";
import { tryParseJson } from "./jsonUtils";
import { readTaskId } from "./opencode";
import { formatTitle } from "./format";

export const detectIncidents = (
  logs: Log[],
  agentLogs: Log[],
  opencodeEvents: OpencodeEvent[]
): Incident[] => {
  const incidents: Incident[] = [];
  const incidentId = (source: string, id: string | number, type: string) =>
    `incident-${source}-${id}-${type}`;

  for (const log of logs) {
    const level = (log.level || "").toLowerCase();
    if (level === "error") {
      const parsed = tryParseJson(log.message)?.value;
      if (parsed && typeof parsed === "object") {
        const message = typeof parsed.message === "string" ? parsed.message : "System error occurred";
        const event = typeof parsed.event === "string" ? parsed.event : "error";
        const eventPrefix = event === "tool.command.result" ? "command" : "system";

        if (event.includes("repair")) {
          incidents.push({
            id: incidentId("system", log.id, "repair"),
            ts: log.ts,
            type: "repair",
            severity: "high",
            taskId: log.task_id || null,
            source: "system",
            message: message,
            details: parsed,
            relatedEventIds: [`${eventPrefix}-${log.id}`],
            acknowledged: false
          });
        } else {
          incidents.push({
            id: incidentId("system", log.id, "error"),
            ts: log.ts,
            type: "error",
            severity: level === "error" ? "high" : "medium",
            taskId: log.task_id || null,
            source: "system",
            message: message,
            details: parsed,
            relatedEventIds: [`${eventPrefix}-${log.id}`],
            acknowledged: false
          });
        }
      }
    }

    if (level === "warn" && log.message.toLowerCase().includes("timeout")) {
      incidents.push({
        id: incidentId("system", log.id, "timeout"),
        ts: log.ts,
        type: "timeout",
        severity: "high",
        taskId: log.task_id || null,
        source: "system",
        message: "Operation timeout detected",
        details: { message: log.message },
        relatedEventIds: [`system-${log.id}`],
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
        id: incidentId("agent", log.id, timedOut ? "timeout" : "error"),
        ts: log.ts,
        type: timedOut ? "timeout" : "error",
        severity: "high",
        taskId: taskId,
        source: "agent",
        message: message,
        details: parsed,
        relatedEventIds: [`agent-${log.id}`],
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
        id: incidentId("opencode", event.id, "error"),
        ts: event.ts,
        type: "error",
        severity: "medium",
        taskId: taskId || null,
        source: "opencode",
        message: error || `OpenCode error: ${type}`,
        details: parsed,
        relatedEventIds: [`opencode-${event.id}`],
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
      const parsed = tryParseJson(log.message)?.value;
      const parsedObj = parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
      const event = parsedObj && typeof parsedObj.event === "string" ? parsedObj.event : "";
      const prefix = event === "tool.command.result" ? "command" : "system";
      results.push({
        id: `${prefix}-${log.id}`,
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
  _opencodeEvents: OpencodeEvent[]
): TaskTimelineEvent[] => {
  const events: TaskTimelineEvent[] = [];

  const criticalEvents = new Set([
    "task.dispatched",
    "task.blocked",
    "task.completed",
    "task.retry_requested",
    "phase.started",
    "phase.completed",
    "phase.failed",
    "phase.retry_scheduled",
    "phase.max_attempts_exceeded",
    "phase.response.timed_out",
    "phase.artifact.missing_or_invalid",
    "worktree.merge.failed",
    "worktree.merge.preflight.failed",
    "worktree.merge.auto_resolved",
    "worktree.phase.committed",
    "worktree.commit.failed",
    "worktree.commit.skipped",
    "worktree.no_changes",
    "openapi.assemble.failed",
    "openapi.assemble.updated",
    "openapi.assemble.skipped",
    "config.assemble.failed",
    "config.assemble.updated",
    "config.assemble.skipped"
  ]);

  const derivePhase = (event: string, parsed: Record<string, unknown>) => {
    const phase = typeof parsed.phase === "string" ? parsed.phase : "";
    const step = typeof parsed.step === "string" ? parsed.step : "";
    const contextEvent = typeof parsed.context_event === "string" ? parsed.context_event : "";
    if (phase) return phase;
    if (step) return step;
    if (contextEvent.startsWith("worktree.")) return "worktree";
    if (event.startsWith("worktree.")) return "worktree";
    if (event.startsWith("tool.")) return "tool";
    if (event.startsWith("task.")) return "task";
    if (event.startsWith("plan.")) return "plan";
    return "system";
  };

  const buildMessage = (event: string, parsed: Record<string, unknown>, level: string) => {
    const reason = typeof parsed.reason === "string" ? parsed.reason : "";
    const status = typeof parsed.status === "string" ? parsed.status : "";
    const delay = typeof parsed.delay_seconds === "number" ? parsed.delay_seconds : null;
    const phaseLabel = typeof parsed.phase === "string" ? parsed.phase : "";
    const conflicts = Array.isArray(parsed.conflicts)
      ? (parsed.conflicts as unknown[]).filter((item) => typeof item === "string").join(", ")
      : "";
    const command = typeof parsed.command === "string" ? parsed.command : "";
    const exitCodeValue = parsed.exit_code;
    const exitCode =
      typeof exitCodeValue === "number"
        ? exitCodeValue
        : typeof exitCodeValue === "string" && exitCodeValue.trim()
          ? Number(exitCodeValue)
          : null;
    const contextEvent = typeof parsed.context_event === "string" ? parsed.context_event : "";

    const truncate = (value: string, max = 120) => {
      if (value.length <= max) return value;
      return `${value.slice(0, max - 1)}…`;
    };

    switch (event) {
      case "task.dispatched":
        return `Dispatched${phaseLabel ? ` (${phaseLabel})` : ""}.`;
      case "task.blocked":
        return reason ? `Task blocked: ${reason}` : "Task blocked.";
      case "task.completed":
        return "Task completed.";
      case "task.retry_requested":
        return "Retry requested.";
      case "phase.started":
        return "Phase started.";
      case "phase.completed":
        return status ? `Phase completed (${status}).` : "Phase completed.";
      case "phase.failed":
        return reason ? `Phase failed: ${reason}` : "Phase failed.";
      case "phase.retry_scheduled":
        return `Retry scheduled${delay !== null ? ` in ${delay}s` : ""}${reason ? `: ${reason}` : ""}.`;
      case "phase.max_attempts_exceeded":
        return reason ? `Max attempts exceeded: ${reason}` : "Max attempts exceeded.";
      case "phase.response.timed_out":
        return "Agent response timed out.";
      case "phase.artifact.missing_or_invalid":
        return reason ? `Artifact missing/invalid: ${reason}` : "Artifact missing or invalid.";
      case "worktree.merge.failed":
        return `Merge failed${reason ? `: ${reason}` : ""}${conflicts ? ` (conflicts: ${conflicts})` : ""}.`;
      case "worktree.merge.preflight.failed":
        return `Merge preflight failed${reason ? `: ${reason}` : ""}${conflicts ? ` (conflicts: ${conflicts})` : ""}.`;
      case "worktree.merge.auto_resolved":
        return `Merge auto-resolved${conflicts ? ` (conflicts: ${conflicts})` : ""}.`;
      case "worktree.phase.committed":
        return `Committed ${phaseLabel || "changes"}.`;
      case "worktree.commit.failed":
        return reason ? `Commit failed: ${reason}` : "Commit failed.";
      case "worktree.commit.skipped":
        return reason ? `Commit skipped: ${reason}` : "Commit skipped.";
      case "worktree.no_changes":
        return "No changes to commit.";
      case "openapi.assemble.failed":
        return reason ? `OpenAPI assembly failed: ${reason}` : "OpenAPI assembly failed.";
      case "openapi.assemble.updated":
        return "OpenAPI assembled.";
      case "openapi.assemble.skipped":
        return reason ? `OpenAPI assembly skipped: ${reason}` : "OpenAPI assembly skipped.";
      case "config.assemble.failed":
        return reason ? `Config assembly failed: ${reason}` : "Config assembly failed.";
      case "config.assemble.updated":
        return "Config assembled.";
      case "config.assemble.skipped":
        return reason ? `Config assembly skipped: ${reason}` : "Config assembly skipped.";
      case "tool.command.result": {
        const commandSnippet = command ? truncate(command) : "command";
        const exitLabel = exitCode !== null && !Number.isNaN(exitCode)
          ? ` (exit ${exitCode})`
          : "";
        const contextLabel = contextEvent ? ` for ${formatTitle(contextEvent.replace(/[.]+/g, " "))}` : "";
        return `Command output${exitLabel}${contextLabel}: ${commandSnippet}`;
      }
      default:
        if (typeof parsed.message === "string" && parsed.message) return parsed.message;
        if (event) return event;
        return level === "error" ? "System error." : level === "warn" ? "System warning." : "System event.";
    }
  };

  const resolveType = (event: string, level: string): TaskTimelineEvent["type"] => {
    if (event === "phase.started" || event === "task.dispatched") return "phase_start";
    if (event === "phase.completed" || event === "task.completed") return "phase_end";
    if (event.includes("blocked") || event.includes("failed") || level === "error") return "error";
    if (event.includes("retry") || event.includes("timed_out") || level === "warn") return "warning";
    if (event.startsWith("worktree.")) return "tool_exec";
    return "tool_exec";
  };

  for (const log of logs.filter(l => l.task_id === taskId)) {
    const parsed = tryParseJson(log.message)?.value;
    if (!parsed || typeof parsed !== "object") continue;
    const parsedObj = parsed as Record<string, unknown>;
    const event = typeof parsedObj.event === "string" ? parsedObj.event : "";
    const level = (log.level || "").toLowerCase();
    if (!criticalEvents.has(event) && level !== "warn" && level !== "error") continue;

    const phase = derivePhase(event, parsedObj);
    const isCommand = event === "tool.command.result";
    const prefix = isCommand ? "command" : "system";
    events.push({
      id: `${prefix}-${log.id}`,
      ts: log.ts,
      taskId,
      phase,
      type: resolveType(event, level),
      message: buildMessage(event, parsedObj, level),
      source: "system",
      event: event || undefined,
      logRef: `${prefix}-${log.id}`
    });
  }

  for (const log of agentLogs.filter(l => l.task_id === taskId)) {
    const parsed = tryParseJson(log.message)?.value;
    const parsedObj = parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
    const agent = log.agent_name || (parsedObj && typeof parsedObj.agent === "string" ? parsedObj.agent : "") || log.source;
    const error = parsedObj && typeof parsedObj.error === "string" ? parsedObj.error : null;
    const timedOut = Boolean(parsedObj && parsedObj.timed_out);
    const isError = Boolean(error || timedOut || (log.source || "").toLowerCase().includes("error"));
    const isWarning = Boolean((log.source || "").toLowerCase().includes("warn"));
    const phase = log.phase || agent || "agent";

    events.push({
      id: `agent-${log.id}`,
      ts: log.ts,
      taskId,
      phase,
      type: isError ? "error" : isWarning ? "warning" : "agent_call",
      agent,
      message: error || (timedOut ? "Agent timed out." : "Agent output received."),
      source: "agent",
      logRef: `agent-${log.id}`
    });
  }

  return events.sort((a, b) => new Date(a.ts).getTime() - new Date(b.ts).getTime());
};
