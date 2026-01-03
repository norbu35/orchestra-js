import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  DEFAULT_FEED_FILTERS,
  EVENT_TYPE_LABELS,
  FEED_FILTERS,
  FOLLOW_EVENT_LIMIT,
  PHASE_AGENT_LABELS,
  PHASE_ORDER,
  POLL_MS
} from "./lib/constants";
import type { FeedFilterId } from "./lib/constants";
import type { AgentLogFilterMeta, AlertRule, Incident, LiveEvent, Log, Task, GlobalSearchResult, TaskTimelineEvent } from "./lib/types";
import { DEFAULT_ALERT_RULES } from "./lib/types";
import {
  formatAgentFilterLabel,
  formatDuration,
  formatTitle,
  parseTimestamp,
  sortFilterEntries
} from "./lib/format";
import { categorizeOpencodeType, readTaskId } from "./lib/opencode";
import { extractSummary, tryParseJson } from "./lib/jsonUtils";
import { getAgentLogFilterMeta, getAgentLogTokenSummary } from "./lib/logParsing";
import { formatLiveMessage, renderAgentLogMessage, renderSystemLogMessage } from "./lib/logRenderers";
import { useAutoScroll, useMessageThreads, useOpencodeStream, useOrchestratorWebsocket } from "./hooks";
import { checkAlertRules, detectIncidents, performGlobalSearch, buildTaskTimeline } from "./lib/incidentDetection";
import { exportSystemLogs, exportAgentLogs, exportOpencodeEvents, exportIncidentReport } from "./lib/exportUtils";
import {
  ActivityStreamPanel,
  AgentLogsPanel,
  ControlsBar,
  HeaderBar,
  MessagesPanel,
  StatsSection,
  SystemLogsPanel,
  TaskBoardSection
} from "./components";
import { IncidentPanel } from "./components/IncidentPanel";
import { TimelineView } from "./components/TimelineView";
import { GlobalSearch } from "./components/GlobalSearch";

export default function App() {
  const [view, setView] = useState<"overview" | "activity" | "logs" | "messages">("overview");
  const [error, setError] = useState<string | null>(null);
  const [errorSource, setErrorSource] = useState<"poll" | "action" | null>(null);
  const { events: opencodeEvents, connected: streamConnected, clearEvents: clearStream } = useOpencodeStream();

  const {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    connected: pollConnected,
    lastUpdateAt: lastPollAt,
    reload
  } = useOrchestratorWebsocket();
  
  const loadTasks = reload;
  const loadLogs = reload;
  const loadAgentLogs = reload;

  const {
    messageThreads,
    runningTasks,
    messageTaskTab,
    setMessageTaskTab,
    messageTaskCounts
  } = useMessageThreads(opencodeEvents, tasks);
  const [logFilter, setLogFilter] = useState("");
  const [agentLogFilter, setAgentLogFilter] = useState("");
  const [showAdvancedLogs, setShowAdvancedLogs] = useState(false);
  const [feedFilter, setFeedFilter] = useState("");
  const [feedFilters, setFeedFilters] = useState<Record<FeedFilterId, boolean>>(
    () => ({ ...DEFAULT_FEED_FILTERS })
  );
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});
  const [onlyAlerts, setOnlyAlerts] = useState(false);
  const [logLimit, setLogLimit] = useState(120);
  const [logLevelFilter, setLogLevelFilter] = useState<string>("all");
  const [agentLogLimit, setAgentLogLimit] = useState(120);
  const [agentTypeFilters, setAgentTypeFilters] = useState<Record<string, boolean>>({});
  const [agentNameFilters, setAgentNameFilters] = useState<Record<string, boolean>>({});
  const [agentModelFilters, setAgentModelFilters] = useState<Record<string, boolean>>({});
  const [followFeed, setFollowFeed] = useState(true);
  const [followMessages, setFollowMessages] = useState(true);
  const [followAgentLogs, setFollowAgentLogs] = useState(true);
  const liveFeedRef = useRef<HTMLDivElement | null>(null);
  const messageFeedRef = useRef<HTMLDivElement | null>(null);
  const agentLogsRef = useRef<HTMLDivElement | null>(null);

  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [alertRules, setAlertRules] = useState<AlertRule[]>(DEFAULT_ALERT_RULES);
  const [globalSearchQuery, setGlobalSearchQuery] = useState("");
  const [globalSearchResults, setGlobalSearchResults] = useState<GlobalSearchResult[]>([]);
  const [selectedTimelineTask, setSelectedTimelineTask] = useState<string | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<TaskTimelineEvent[]>([]);
  const [highlightedTimelineEventId, setHighlightedTimelineEventId] = useState<string | null>(null);
  const [highlightedLogRef, setHighlightedLogRef] = useState<string | null>(null);
  const [showNotifications, setShowNotifications] = useState(true);
  const [notificationPermission, setNotificationPermission] = useState<NotificationPermission>("default");

  const postJson = async (url: string) => {
    const res = await fetch(url, { method: "POST" });
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    if (!res.ok) {
      const detail =
        (payload as { detail?: string } | null)?.detail ||
        (payload as { error?: string } | null)?.error ||
        res.statusText ||
        "Request failed";
      throw new Error(detail);
    }
    return payload;
  };

  async function start() {
    setStatus("starting");
    setError(null);
    setErrorSource(null);
    try {
      await postJson("/api/plan/load");
      await postJson("/api/run");
      setStatus("running");
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (message.toLowerCase().includes("already running")) {
        setStatus("running");
        return;
      }
      setStatus("idle");
      setError(message);
      setErrorSource("action");
    }
  }

  async function stop() {
    try {
      await postJson("/api/stop");
      setStatus("stopping");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setErrorSource("action");
    }
  }

  async function pause() {
    try {
      await postJson("/api/pause");
      setStatus("paused");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setErrorSource("action");
    }
  }

  async function resume() {
    try {
      await postJson("/api/resume");
      setStatus("running");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setErrorSource("action");
    }
  }

  async function toggleRun() {
    if (status === "paused") {
      await resume();
      return;
    }
    if (status === "running" || status === "starting") {
      await stop();
    } else {
      await start();
    }
  }

  async function resetStore() {
    const ok = window.confirm("Reset all tasks and logs? This cannot be undone.");
    if (!ok) return;
    await fetch("/api/reset", { method: "POST" });
    setStatus("idle");
    clearStream();
    await Promise.all([loadTasks(), loadLogs(), loadAgentLogs()]);
  }

  async function clearLogs() {
    const ok = window.confirm("Clear logs? This cannot be undone.");
    if (!ok) return;
    await fetch("/api/logs/clear", { method: "POST" });
    await Promise.all([loadLogs(), loadAgentLogs()]);
  }

  async function retryTask(taskId: string) {
    try {
      await postJson(`/api/tasks/${taskId}/retry`);
      await loadTasks();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setErrorSource("action");
    }
  }

  const viewLogsForTask = (taskId: string) => {
    setView("logs");
    setAgentLogFilter(taskId);
    setOnlyAlerts(false);
    requestAnimationFrame(() => {
      document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };

  const jumpToLog = (logRef: string, taskId?: string | null) => {
    const [source, ...rest] = logRef.split("-");
    const id = rest.join("-");
    setView("logs");
    setOnlyAlerts(false);
    setHighlightedLogRef(null);
    requestAnimationFrame(() => setHighlightedLogRef(logRef));
    if (source === "system") {
      setLogFilter(taskId || "");
      setLogLimit((prev) => Math.max(prev, 200));
      requestAnimationFrame(() => {
        document.getElementById("system-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
        document.getElementById(`system-log-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      return;
    }
    if (source === "agent") {
      setAgentLogFilter(taskId || "");
      setAgentLogLimit((prev) => Math.max(prev, 200));
      requestAnimationFrame(() => {
        document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
        document.getElementById(`agent-log-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
  };

  const scrollToSection = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const setAllFeedFilters = (enabled: boolean) => {
    setFeedFilters(
      FEED_FILTERS.reduce((acc, filter) => {
        acc[filter.id] = enabled;
        return acc;
      }, {} as Record<FeedFilterId, boolean>)
    );
  };

  const setOpenCodeOnlyFilters = () => {
    setFeedFilters(
      FEED_FILTERS.reduce((acc, filter) => {
        acc[filter.id] = !["system", "agent"].includes(filter.id);
        return acc;
      }, {} as Record<FeedFilterId, boolean>)
    );
  };

  const toggleTaskDetails = (taskId: string) => {
    setExpandedTasks((prev) => ({ ...prev, [taskId]: !prev[taskId] }));
  };

  const formatTaskTabLabel = (task: Task) => {
    const title = task.payload?.title || "Untitled";
    const base = `${task.id} — ${title}`;
    if (base.length <= 40) return base;
    return `${base.slice(0, 37)}...`;
  };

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

  const orchestrationStatus = useMemo(() => {
    const running = stats.running;
    const queued = stats.pending + stats.retry;
    const blocked = stats.blocked;
    const stopped = stats.stopped;
    const base = {
      label: "Idle",
      tone: "status-pending",
      detail: "" as string | null
    };

    if (status === "paused") {
      return {
        label: "Paused",
        tone: "status-pending",
        detail: running ? `${running} active` : "No active tasks"
      };
    }
    if (status === "starting") {
      return {
        label: "Starting",
        tone: "status-pending",
        detail: queued ? `${queued} queued` : null
      };
    }
    if (status === "stopping") {
      return {
        label: "Stopping",
        tone: "status-blocked",
        detail: running ? `${running} active` : null
      };
    }
    if (status === "running") {
      if (running > 0) {
        return { label: "Running", tone: "status-running", detail: `${running} active` };
      }
      if (queued > 0) {
        return { label: "Waiting", tone: "status-pending", detail: `${queued} queued` };
      }
      if (blocked > 0) {
        return { label: "Blocked", tone: "status-blocked", detail: `${blocked} blocked` };
      }
      return { ...base, label: "Idle" };
    }

    if (running > 0) {
      return { label: "Active", tone: "status-running", detail: `${running} active` };
    }
    if (queued > 0) {
      return { label: "Ready", tone: "status-pending", detail: `${queued} queued` };
    }
    if (blocked > 0) {
      return { label: "Blocked", tone: "status-blocked", detail: `${blocked} blocked` };
    }
    if (stopped > 0) {
      return { label: "Stopped", tone: "status-blocked", detail: `${stopped} stopped` };
    }
    return base;
  }, [stats, status]);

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

  const pollHealthy = useMemo(() => {
    if (!pollConnected || !lastPollAt) return false;
    return Date.now() - lastPollAt < POLL_MS * 3;
  }, [pollConnected, lastPollAt]);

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

  const tokenTotals = useMemo(() => {
    let input = 0;
    let output = 0;
    for (const log of agentLogs) {
      const summary = getAgentLogTokenSummary(log);
      if (!summary) continue;
      const inputValue = Number(summary.input);
      const outputValue = Number(summary.output);
      if (Number.isFinite(inputValue)) input += inputValue;
      if (Number.isFinite(outputValue)) output += outputValue;
    }
    return { input, output, total: input + output };
  }, [agentLogs]);

  const planRepairNotice = useMemo(() => {
    const formatTasks = (value: unknown) => {
      if (Array.isArray(value)) {
        return value.filter((entry) => typeof entry === "string").join(", ") || null;
      }
      return null;
    };
    const toNum = (value: unknown) => {
      const num = typeof value === "number" ? value : Number(value);
      return Number.isFinite(num) ? num : null;
    };
    const buildExhaustedNotice = (parsed: Record<string, unknown>, suffix: string) => {
      const maxAttempts = typeof parsed.max_attempts === "number" ? parsed.max_attempts : undefined;
      const finalErrorCount =
        typeof parsed.final_error_count === "number" ? parsed.final_error_count : undefined;
      const sampleErrors = Array.isArray(parsed.errors_sample)
        ? (parsed.errors_sample as unknown[]).filter((entry) => typeof entry === "string").slice(0, 3)
        : [];
      const sample = sampleErrors.length ? ` Example: ${sampleErrors.join(" · ")}` : "";
      return {
        message: `Plan repair exhausted after ${maxAttempts ?? "?"} attempt(s)${finalErrorCount ? ` (${finalErrorCount} remaining issue${finalErrorCount === 1 ? "" : "s"})` : ""}.${suffix}${sample}`,
        variant: "error"
      } as const;
    };

    const latestRelevant = logs.find((log) => {
      const parsed = tryParseJson(log.message)?.value;
      if (!parsed || typeof parsed !== "object") return false;
      const event = typeof (parsed as any).event === "string" ? (parsed as any).event : "";
      return event.startsWith("plan.repair") || event.startsWith("plan.load");
    });
    if (!latestRelevant) return null;

    const parsedResult = tryParseJson(latestRelevant.message)?.value;
    if (!parsedResult || typeof parsedResult !== "object") return null;
    const parsed = parsedResult as Record<string, unknown>;
    const event = typeof parsed.event === "string" ? parsed.event : "";

    const attempt = typeof parsed.attempt === "number" ? parsed.attempt : undefined;
    const maxAttempts = typeof parsed.max_attempts === "number" ? parsed.max_attempts : undefined;
    const reason = typeof parsed.reason === "string" ? parsed.reason : undefined;
    const errorCount = typeof parsed.error_count === "number" ? parsed.error_count : undefined;
    const durationMs = typeof parsed.duration_ms === "number" ? parsed.duration_ms : undefined;
    const model = typeof parsed.model === "string" ? parsed.model : undefined;
    const taskList = formatTasks(parsed.task_ids);

    if (event === "plan.load.failed") {
      const latestRepairExhausted = logs.find((log) => {
        const parsed = tryParseJson(log.message)?.value;
        return Boolean(parsed && typeof parsed === "object" && (parsed as any).event === "plan.repair.exhausted");
      });
      const loadFailedId = toNum(latestRelevant.id);
      const exhaustedId = latestRepairExhausted ? toNum(latestRepairExhausted.id) : null;
      const sameRun =
        loadFailedId !== null
        && exhaustedId !== null
        && loadFailedId >= exhaustedId
        && loadFailedId - exhaustedId <= 10;
      if (latestRepairExhausted && sameRun) {
        const exhaustedParsed = tryParseJson(latestRepairExhausted.message)?.value;
        if (exhaustedParsed && typeof exhaustedParsed === "object") {
          return buildExhaustedNotice(exhaustedParsed as Record<string, unknown>, " Plan load failed.");
        }
      }
      return {
        message: `Plan load failed${reason ? `: ${reason}` : ""}.`,
        variant: "error"
      };
    }

    if (event === "plan.load.succeeded") {
      const taskCount = typeof parsed.task_count === "number" ? parsed.task_count : undefined;
      return {
        message: `Plan loaded successfully${taskCount ? ` (${taskCount} tasks)` : ""}.`,
        variant: "info"
      };
    }

    switch (event) {
        case "plan.repair.started":
          return {
            message: `Plan repair started${errorCount ? ` (${errorCount} issue${errorCount === 1 ? "" : "s"})` : ""}.`,
            variant: "info"
          };
        case "plan.repair.llm.request.started":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} sent to Strategist${model ? ` (${model})` : ""}${taskList ? ` targeting ${taskList}` : ""}. Waiting for response…`,
            variant: "info"
          };
        case "plan.repair.llm.response.received":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} received response${durationMs ? ` in ${formatDuration(durationMs)}` : ""}. Validating…`,
            variant: "info"
          };
        case "plan.repair.targeting":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} targeting ${taskList || "the plan"}…`,
            variant: "info"
          };
        case "plan.repair.validation_failed":
          return {
            message:
              attempt && maxAttempts && attempt >= maxAttempts
                ? `Plan repair attempt ${attempt}/${maxAttempts} produced an invalid plan. No attempts remain.`
                : `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} produced an invalid plan${errorCount ? ` (${errorCount} issues)` : ""} and will retry.`,
            variant: "warning"
          };
        case "plan.repair.failed":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} failed${reason ? `: ${reason}` : ""}.`,
            variant: "warning"
          };
        case "plan.repair.succeeded":
          return {
            message: `Plan repair succeeded on attempt ${attempt ?? "?"}/${maxAttempts ?? "?"}.`,
            variant: "info"
          };
        case "plan.repair.no_text":
        case "plan.repair.no_yaml":
        case "plan.repair.invalid_yaml":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} could not parse the response and will retry.`,
            variant: "warning"
          };
        case "plan.repair.exhausted":
          return buildExhaustedNotice(parsed, "");
        default:
          return null;
    }
  }, [logs]);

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

  const filteredLogs = useMemo(() => {
    const needle = logFilter.trim().toLowerCase();
    let base = onlyAlerts
      ? logs.filter((l) => ["warn", "error"].includes((l.level || "").toLowerCase()))
      : logs;
    if (logLevelFilter !== "all") {
      base = base.filter((l) => (l.level || "info").toLowerCase() === logLevelFilter);
    }
    if (!needle) return base;
    return base.filter((l) =>
      `${l.ts} ${l.task_id ?? ""} ${l.level ?? ""} ${l.message}`.toLowerCase().includes(needle)
    );
  }, [logs, logFilter, onlyAlerts, logLevelFilter]);

  const agentLogMetaMap = useMemo(() => {
    const map = new Map<string, AgentLogFilterMeta>();
    agentLogs.forEach((log) => {
      map.set(String(log.id), getAgentLogFilterMeta(log));
    });
    return map;
  }, [agentLogs]);

  const agentFilterCounts = useMemo(() => {
    const typeCounts: Record<string, number> = {};
    const agentCounts: Record<string, number> = {};
    const modelCounts: Record<string, number> = {};
    agentLogs.forEach((log) => {
      const meta = agentLogMetaMap.get(String(log.id)) ?? { source: "Unknown", agent: "Unknown", model: "Unknown" };
      const typeKey = meta.source || "Unknown";
      const agentKey = meta.agent || "Unknown";
      const modelKey = meta.model || "Unknown";
      typeCounts[typeKey] = (typeCounts[typeKey] || 0) + 1;
      agentCounts[agentKey] = (agentCounts[agentKey] || 0) + 1;
      modelCounts[modelKey] = (modelCounts[modelKey] || 0) + 1;
    });
    return { typeCounts, agentCounts, modelCounts };
  }, [agentLogs, agentLogMetaMap]);

  useEffect(() => {
    const sync = (prev: Record<string, boolean>, keys: string[]) => {
      let next = { ...prev };
      let changed = false;
      keys.forEach((key) => {
        if (!(key in next)) {
          next[key] = true;
          changed = true;
        }
      });
      Object.keys(next).forEach((key) => {
        if (!keys.includes(key)) {
          delete next[key];
          changed = true;
        }
      });
      return changed ? next : prev;
    };

    setAgentTypeFilters((prev) => sync(prev, Object.keys(agentFilterCounts.typeCounts)));
    setAgentNameFilters((prev) => sync(prev, Object.keys(agentFilterCounts.agentCounts)));
    setAgentModelFilters((prev) => sync(prev, Object.keys(agentFilterCounts.modelCounts)));
  }, [agentFilterCounts]);

  const setAllAgentFilters = (value: boolean) => {
    setAgentTypeFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.typeCounts).map((key) => [key, value]))
    );
    setAgentNameFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.agentCounts).map((key) => [key, value]))
    );
    setAgentModelFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.modelCounts).map((key) => [key, value]))
    );
  };

  const filteredAgentLogs = useMemo(() => {
    const needle = agentLogFilter.trim().toLowerCase();
    const base = onlyAlerts
      ? agentLogs.filter((l) =>
          ["warn", "error"].some((level) => (l.source || "").toLowerCase().includes(level))
        )
      : agentLogs;
    const typeKeys = Object.keys(agentTypeFilters);
    const agentKeys = Object.keys(agentNameFilters);
    const modelKeys = Object.keys(agentModelFilters);
    const selectedTypes = typeKeys.filter((key) => agentTypeFilters[key]);
    const selectedAgents = agentKeys.filter((key) => agentNameFilters[key]);
    const selectedModels = modelKeys.filter((key) => agentModelFilters[key]);
    const anySelected = selectedTypes.length + selectedAgents.length + selectedModels.length > 0;
    const hasFilters = typeKeys.length + agentKeys.length + modelKeys.length > 0;
    return base.filter((l) => {
      const meta = agentLogMetaMap.get(String(l.id)) ?? { source: "Unknown", agent: "Unknown", model: "Unknown" };
      const typeKey = meta.source || "Unknown";
      const agentKey = meta.agent || "Unknown";
      const modelKey = meta.model || "Unknown";
      if (hasFilters && !anySelected) return false;
      if (anySelected) {
        const matchType = selectedTypes.length > 0 && selectedTypes.includes(typeKey);
        const matchAgent = selectedAgents.length > 0 && selectedAgents.includes(agentKey);
        const matchModel = selectedModels.length > 0 && selectedModels.includes(modelKey);
        if (!matchType && !matchAgent && !matchModel) return false;
      }
      if (!needle) return true;
      return `${l.ts} ${l.task_id ?? ""} ${l.source ?? ""} ${l.message}`.toLowerCase().includes(needle);
    });
  }, [agentLogs, agentLogFilter, onlyAlerts, agentLogMetaMap, agentTypeFilters, agentNameFilters, agentModelFilters]);

  const orderedAgentLogs = useMemo(
    () => [...filteredAgentLogs].slice(0, agentLogLimit),
    [filteredAgentLogs, agentLogLimit]
  );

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
      const phaseKey = task.current_phase || task.status;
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

  useAutoScroll(liveFeedRef, [filteredLiveEvents.length], followFeed, "top");
  useAutoScroll(messageFeedRef, [messageThreads.length], followMessages);
  useAutoScroll(agentLogsRef, [orderedAgentLogs.length], followAgentLogs, "top");

  useEffect(() => {
    if ("Notification" in window) {
      setNotificationPermission(Notification.permission);
    }
  }, []);

  useEffect(() => {
    const detected = detectIncidents(logs, agentLogs, opencodeEvents);
    setIncidents(detected);

    const alerts = checkAlertRules(alertRules, logs, agentLogs, tasks);
    alerts.forEach(alertMessage => {
      console.log("[ALERT]", alertMessage);
      if (showNotifications && notificationPermission === "granted") {
        new Notification("Orchestra Alert", {
          body: alertMessage,
          icon: "/favicon.ico"
        });
      }
    });
  }, [logs, agentLogs, opencodeEvents, tasks, alertRules, showNotifications, notificationPermission]);

  useEffect(() => {
    if (globalSearchQuery.trim()) {
      const results = performGlobalSearch(globalSearchQuery, logs, agentLogs, opencodeEvents);
      setGlobalSearchResults(results);
    } else {
      setGlobalSearchResults([]);
    }
  }, [globalSearchQuery, logs, agentLogs, opencodeEvents]);

  const handleExportSystemLogs = () => {
    exportSystemLogs(filteredLogs);
  };

  const handleExportAgentLogs = () => {
    exportAgentLogs(filteredAgentLogs);
  };

  const handleExportIncidents = () => {
    exportIncidentReport(incidents, logs, agentLogs);
  };

  useEffect(() => {
    if (!highlightedLogRef) return;
    const timer = window.setTimeout(() => {
      setHighlightedLogRef(null);
    }, 1400);
    return () => window.clearTimeout(timer);
  }, [highlightedLogRef]);

  useEffect(() => {
    if (!highlightedTimelineEventId) return;
    const timer = window.setTimeout(() => {
      setHighlightedTimelineEventId(null);
    }, 1800);
    return () => window.clearTimeout(timer);
  }, [highlightedTimelineEventId]);

  const handleAcknowledgeIncident = (incidentId: string) => {
    setIncidents(prev => prev.map(i =>
      i.id === incidentId ? { ...i, acknowledged: true } : i
    ));
  };

  const handleClearAllIncidents = () => {
    if (window.confirm("Clear all incidents? This cannot be undone.")) {
      setIncidents([]);
    }
  };

  const handleTaskClick = (taskId: string) => {
    setAgentLogFilter(taskId);
    setView("logs");
    requestAnimationFrame(() => {
      document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };

  const handleViewTimeline = (taskId: string, highlightEventId?: string | null) => {
    const events = buildTaskTimeline(taskId, logs, agentLogs, opencodeEvents);
    const highlight = highlightEventId && events.some((e) => e.id === highlightEventId)
      ? highlightEventId
      : null;
    setTimelineEvents(events);
    setSelectedTimelineTask(taskId);
    setHighlightedTimelineEventId(null);
    if (highlight) {
      requestAnimationFrame(() => setHighlightedTimelineEventId(highlight));
    }
    setView("logs");
    requestAnimationFrame(() => {
      document.getElementById("timeline-view")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };

  const handleViewBlockedDetails = (taskId: string) => {
    const highlight = blockedEventIdByTask[taskId] || null;
    handleViewTimeline(taskId, highlight);
  };

  const handleNavigateToEvent = (eventId: string) => {
    const [source, ...rest] = eventId.split("-");
    const id = rest.join("-");

    if (source === "system") {
      const log = logs.find(l => l.id.toString() === id);
      jumpToLog(eventId, log?.task_id || null);
    } else if (source === "agent") {
      const log = agentLogs.find(l => l.id.toString() === id);
      jumpToLog(eventId, log?.task_id || null);
    } else if (source === "opencode") {
    setView("logs");
      requestAnimationFrame(() => {
        document.getElementById("activity-stream")?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
  };

  const handleGlobalSearchResultClick = (result: GlobalSearchResult) => {
    setAgentLogFilter(result.id);

    if (result.taskId) {
      handleTaskClick(result.taskId);
    }
  };

  const toggleAlertRule = (ruleId: string) => {
    setAlertRules(prev => prev.map(rule =>
      rule.id === ruleId ? { ...rule, enabled: !rule.enabled } : rule
    ));
  };

  const requestNotificationPermission = async () => {
    if ("Notification" in window && Notification.permission === "default") {
      const permission = await Notification.requestPermission();
      setNotificationPermission(permission);
      if (permission === "granted") {
        setShowNotifications(true);
      }
    }
  };

  return (
    <div className="app">
      <HeaderBar status={orchestrationStatus} />
      <StatsSection stats={stats} tokenTotals={tokenTotals} />

      {planRepairNotice && (
        <div className={`notice ${planRepairNotice.variant ?? ""}`}>
          {planRepairNotice.message}
        </div>
      )}

      {stats.blocked > 0 && (
        <div className="notice">
          {stats.blocked} task(s) blocked. Inspect Agent Logs for errors.
        </div>
      )}
      {error && <div className="notice error">{error}</div>}

      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
        <ControlsBar
          view={view}
          setView={setView}
          status={status}
          toggleRun={toggleRun}
          pause={pause}
          resetStore={resetStore}
          scrollToSection={scrollToSection}
        />
        <GlobalSearch
          searchQuery={globalSearchQuery}
          onSearchChange={setGlobalSearchQuery}
          results={globalSearchResults}
          onResultClick={handleGlobalSearchResultClick}
        />
        {incidents.filter(i => !i.acknowledged).length > 0 && (
          <button
            className="badge status-pill status-blocked"
            onClick={() => {
              setView("activity");
              requestAnimationFrame(() => {
                document.getElementById("incidents")?.scrollIntoView({ behavior: "smooth", block: "start" });
              });
            }}
            type="button"
          >
            {incidents.filter(i => !i.acknowledged).length} Incidents
          </button>
        )}
        {notificationPermission === "default" && (
          <button
            className="chip"
            onClick={requestNotificationPermission}
            type="button"
          >
            Enable Alerts
          </button>
        )}
      </div>

      {view === "overview" && (
        <TaskBoardSection
          tasks={tasks}
          activeTaskCards={activeTaskCards}
          expandedTasks={expandedTasks}
          toggleTaskDetails={toggleTaskDetails}
          retryTask={retryTask}
          viewLogsForTask={viewLogsForTask}
          viewTimelineForTask={handleViewTimeline}
          viewBlockedDetails={handleViewBlockedDetails}
          blockedEventIdByTask={blockedEventIdByTask}
        />
      )}

      {view === "activity" && (
        <>
          <IncidentPanel
            incidents={incidents}
            onAcknowledge={handleAcknowledgeIncident}
            onClearAll={handleClearAllIncidents}
            onNavigateToEvent={handleNavigateToEvent}
            onFilterByTask={handleTaskClick}
          />
          <ActivityStreamPanel
            streamConnected={streamConnected}
            pollHealthy={pollHealthy}
            activitySummary={activitySummary}
            feedFilter={feedFilter}
            setFeedFilter={setFeedFilter}
            feedFilters={feedFilters}
            setFeedFilters={setFeedFilters}
            feedCounts={feedCounts}
            setAllFeedFilters={setAllFeedFilters}
            setOpenCodeOnlyFilters={setOpenCodeOnlyFilters}
            clearStream={clearStream}
            filteredLiveEvents={filteredLiveEvents}
            liveFeedRef={liveFeedRef}
            followFeed={followFeed}
            setFollowFeed={setFollowFeed}
            formatLiveMessage={formatLiveMessage}
          />
        </>
      )}

      {view === "logs" && (
        <>
          {selectedTimelineTask && (
            <TimelineView
              taskId={selectedTimelineTask}
              taskTitle={tasks.find(t => t.id === selectedTimelineTask)?.payload?.title || "Unknown"}
              events={timelineEvents}
              onClose={() => {
                setSelectedTimelineTask(null);
                setHighlightedTimelineEventId(null);
              }}
              onJumpToLog={jumpToLog}
              highlightedEventId={highlightedTimelineEventId}
            />
          )}
          <SystemLogsPanel
            filteredLogs={filteredLogs}
            logLimit={logLimit}
            setLogLimit={setLogLimit}
            logFilter={logFilter}
            setLogFilter={setLogFilter}
            logLevelFilter={logLevelFilter}
            setLogLevelFilter={setLogLevelFilter}
            onlyAlerts={onlyAlerts}
            setOnlyAlerts={setOnlyAlerts}
            renderSystemLogMessage={renderSystemLogMessage}
            onExport={handleExportSystemLogs}
            onTaskClick={handleTaskClick}
            highlightedLogRef={highlightedLogRef}
          />
          <AgentLogsPanel
            agentLogFilter={agentLogFilter}
            setAgentLogFilter={setAgentLogFilter}
            agentLogLimit={agentLogLimit}
            setAgentLogLimit={setAgentLogLimit}
            clearLogs={clearLogs}
            agentFilterCounts={agentFilterCounts}
            agentTypeFilters={agentTypeFilters}
            setAgentTypeFilters={setAgentTypeFilters}
            agentNameFilters={agentNameFilters}
            setAgentNameFilters={setAgentNameFilters}
            agentModelFilters={agentModelFilters}
            setAgentModelFilters={setAgentModelFilters}
            setAllAgentFilters={setAllAgentFilters}
            sortFilterEntries={sortFilterEntries}
            formatAgentFilterLabel={formatAgentFilterLabel}
            orderedAgentLogs={orderedAgentLogs}
            getAgentLogTokenSummary={getAgentLogTokenSummary}
            renderAgentLogMessage={renderAgentLogMessage}
            agentLogsRef={agentLogsRef}
            followAgentLogs={followAgentLogs}
            setFollowAgentLogs={setFollowAgentLogs}
            onExport={handleExportAgentLogs}
            onTaskClick={handleTaskClick}
            showAdvanced={showAdvancedLogs}
            setShowAdvanced={setShowAdvancedLogs}
            highlightedLogRef={highlightedLogRef}
          />
        </>
      )}

      {view === "messages" && (
        <MessagesPanel
          streamConnected={streamConnected}
          messageThreads={messageThreads}
          runningTasks={runningTasks}
          messageTaskTab={messageTaskTab}
          setMessageTaskTab={setMessageTaskTab}
          messageTaskCounts={messageTaskCounts}
          formatTaskTabLabel={formatTaskTabLabel}
          clearStream={clearStream}
          messageFeedRef={messageFeedRef}
          followMessages={followMessages}
          setFollowMessages={setFollowMessages}
        />
      )}

    </div>
  );
}
