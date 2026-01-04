import { useEffect, useMemo, useState } from "react";

import { POLL_MS } from "./lib/constants";
import { DEFAULT_ALERT_RULES } from "./lib/types";
import type { AlertRule, GlobalSearchResult, Incident, TaskTimelineEvent } from "./lib/types";
import { performGlobalSearch, buildTaskTimeline, detectIncidents, checkAlertRules } from "./lib/incidentDetection";
import { getAgentLogTokenSummary } from "./lib/logParsing";
import { useOpencodeStream, useOrchestratorWebsocket } from "./hooks";
import { useTaskLogic } from "./hooks/useTaskLogic";
import { usePlanRepairLogic } from "./hooks/usePlanRepairLogic";

import {
  ControlsBar,
  HeaderBar,
  StatsSection
} from "./components";
import { GlobalSearch } from "./components/GlobalSearch";

import { OverviewView } from "./views/OverviewView";
import { ActivityView } from "./views/ActivityView";
import { LogsView } from "./views/LogsView";
import { MessagesView } from "./views/MessagesView";

export default function App() {
  const [view, setView] = useState<"overview" | "activity" | "logs" | "messages">("overview");
  const [error, setError] = useState<string | null>(null);
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const [errorSource, setErrorSource] = useState<"poll" | "action" | null>(null);
  const { events: opencodeEvents, connected: streamConnected, clearEvents: clearStream } = useOpencodeStream();

  const {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    apiError,
    systemStatus,
    systemIssues,
    systemLogRef,
    connected: pollConnected,
    lastUpdateAt: lastPollAt,
    reload
  } = useOrchestratorWebsocket();
  
  const loadTasks = reload;
  const loadLogs = reload;
  const loadAgentLogs = reload;

  // Custom Hooks for Logic extraction
  const { stats, activeTaskCards, blockedEventIdByTask } = useTaskLogic(tasks, agentLogs, logs);
  const { planRepairNotice } = usePlanRepairLogic(logs);

  const [agentLogFilter, setAgentLogFilter] = useState("");
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [suppressedIncidentIds, setSuppressedIncidentIds] = useState<Set<string>>(() => new Set());
  const [alertRules, setAlertRules] = useState<AlertRule[]>(DEFAULT_ALERT_RULES);
  const [globalSearchQuery, setGlobalSearchQuery] = useState("");
  const [globalSearchResults, setGlobalSearchResults] = useState<GlobalSearchResult[]>([]);
  
  // Timeline State (Shared between Overview and Logs view mostly, or lifted to App)
  const [selectedTimelineTask, setSelectedTimelineTask] = useState<string | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<TaskTimelineEvent[]>([]);
  const [highlightedTimelineEventId, setHighlightedTimelineEventId] = useState<string | null>(null);
  const [highlightedLogRef, setHighlightedLogRef] = useState<string | null>(null);
  
  const [showNotifications, setShowNotifications] = useState(true);
  const [notificationPermission, setNotificationPermission] = useState<NotificationPermission>("default");

  const pollHealthy = useMemo(() => {
    if (!pollConnected || !lastPollAt) return false;
    return Date.now() - lastPollAt < POLL_MS * 3;
  }, [pollConnected, lastPollAt]);

  const postJson = async (url: string) => {
    const res = await fetch(url, { method: "POST" });
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    if (!res.ok) {
      const detailPayload = (payload as { detail?: unknown } | null)?.detail;
      let detail: string | null = null;
      if (typeof detailPayload === "string") {
        detail = detailPayload;
      } else if (detailPayload && typeof detailPayload === "object") {
        const detailObj = detailPayload as { message?: string; error?: string; code?: string };
        detail = detailObj.message || detailObj.error || detailObj.code || null;
      }
      const message =
        detail ||
        (payload as { error?: string } | null)?.error ||
        res.statusText ||
        "Request failed";
      throw new Error(message);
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

  const handleTaskClick = (taskId: string) => {
    setAgentLogFilter(taskId);
    setView("logs");
    requestAnimationFrame(() => {
      document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };

  const viewLogsForTask = handleTaskClick;

  const jumpToLog = (logRef: string, taskId?: string | null) => {
    const [source, ...rest] = logRef.split("-");
    const id = rest.join("-");
    setView("logs");
    setHighlightedLogRef(null);
    requestAnimationFrame(() => setHighlightedLogRef(logRef));
    if (source === "system") {
      requestAnimationFrame(() => {
        document.getElementById("system-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
        document.getElementById(`system-log-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      return;
    }
    if (source === "command") {
      requestAnimationFrame(() => {
        document.getElementById("command-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
        document.getElementById(`command-log-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      return;
    }
    if (source === "agent") {
      setAgentLogFilter(taskId || "");
      requestAnimationFrame(() => {
        document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
        document.getElementById(`agent-log-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
  };

  const scrollToSection = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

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

  const systemIssueMessage = useMemo(() => {
    if (!Array.isArray(systemIssues) || systemIssues.length === 0) return null;
    const first = systemIssues[0];
    if (first && typeof first === "object" && "message" in first) {
      return (first as { message?: string }).message || null;
    }
    return null;
  }, [systemIssues]);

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

  useEffect(() => {
    if ("Notification" in window) {
      setNotificationPermission(Notification.permission);
    }
  }, []);

  useEffect(() => {
    const detected = detectIncidents(logs, agentLogs, opencodeEvents);
    setIncidents(prev => {
      const acked = new Map(prev.map(i => [i.id, i.acknowledged]));
      return detected
        .filter(i => !suppressedIncidentIds.has(i.id))
        .map(i => ({
          ...i,
          acknowledged: acked.get(i.id) ?? false
        }));
    });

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
  }, [logs, agentLogs, opencodeEvents, tasks, alertRules, showNotifications, notificationPermission, suppressedIncidentIds]);

  useEffect(() => {
    if (globalSearchQuery.trim()) {
      const results = performGlobalSearch(globalSearchQuery, logs, agentLogs, opencodeEvents);
      setGlobalSearchResults(results);
    } else {
      setGlobalSearchResults([]);
    }
  }, [globalSearchQuery, logs, agentLogs, opencodeEvents]);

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
      setSuppressedIncidentIds(prev => {
        const next = new Set(prev);
        incidents.forEach(incident => next.add(incident.id));
        return next;
      });
      setIncidents([]);
    }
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
    } else if (source === "command") {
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
    if (result.id.startsWith("command-")) {
      jumpToLog(result.id, result.taskId);
      return;
    }
    setAgentLogFilter(result.id);

    if (result.taskId) {
      handleTaskClick(result.taskId);
    }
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

      {apiError && (
        <div className="notice warning">
          Orchestrator API error: {apiError}
        </div>
      )}

      {systemStatus !== "ok" && systemIssueMessage && (
        <div className={`notice ${systemStatus === "blocked" ? "warning" : ""}`} style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ flex: 1 }}>
            <strong>System {systemStatus}:</strong> {systemIssueMessage}
            {Array.isArray(systemIssues) && systemIssues.length > 1 && (
              <span> (+{systemIssues.length - 1} more)</span>
            )}
          </div>
          {systemLogRef && (
            <button className="chip" onClick={() => jumpToLog(systemLogRef)} type="button">
              View log
            </button>
          )}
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
        <OverviewView
          tasks={tasks}
          activeTaskCards={activeTaskCards}
          retryTask={retryTask}
          viewLogsForTask={viewLogsForTask}
          viewTimelineForTask={handleViewTimeline}
          viewBlockedDetails={handleViewBlockedDetails}
          blockedEventIdByTask={blockedEventIdByTask}
        />
      )}

      {view === "activity" && (
        <ActivityView
          incidents={incidents}
          onAcknowledgeIncident={handleAcknowledgeIncident}
          onClearAllIncidents={handleClearAllIncidents}
          onNavigateToEvent={handleNavigateToEvent}
          onFilterByTask={handleTaskClick}
          streamConnected={streamConnected}
          pollHealthy={pollHealthy}
          clearStream={clearStream}
          logs={logs}
          agentLogs={agentLogs}
          opencodeEvents={opencodeEvents}
          lastPollAt={lastPollAt}
        />
      )}

      {view === "logs" && (
        <LogsView
          logs={logs}
          agentLogs={agentLogs}
          tasks={tasks}
          selectedTimelineTask={selectedTimelineTask}
          setSelectedTimelineTask={setSelectedTimelineTask}
          timelineEvents={timelineEvents}
          highlightedTimelineEventId={highlightedTimelineEventId}
          setHighlightedTimelineEventId={setHighlightedTimelineEventId}
          jumpToLog={jumpToLog}
          highlightedLogRef={highlightedLogRef}
          agentLogFilter={agentLogFilter}
          setAgentLogFilter={setAgentLogFilter}
          onTaskClick={handleTaskClick}
          clearLogs={clearLogs}
        />
      )}

      {view === "messages" && (
        <MessagesView
          streamConnected={streamConnected}
          opencodeEvents={opencodeEvents}
          tasks={tasks}
          clearStream={clearStream}
        />
      )}

    </div>
  );
}
