import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkBreaks from "remark-breaks";

const POLL_MS = 2000;
const OPENCODE_EVENT_LIMIT = 1500;

type Task = {
  id: string;
  status: string;
  payload: { title?: string };
  depends_on?: string[];
  current_phase?: string | null;
  current_phase_status?: string | null;
  blocked_reason?: string | null;
  retry_at?: string | null;
};

type Log = {
  id: number | string;
  ts: string;
  task_id?: string | null;
  level?: string;
  source?: string;
  message: string;
};

type OpencodeEvent = {
  id: string;
  ts: string;
  seq: number;
  type: string;
  directory?: string | null;
  properties?: Record<string, unknown> | null;
  raw: string;
};

const FEED_FILTERS = [
  { id: "system", label: "System" },
  { id: "agent", label: "Agent" },
  { id: "session.updated", label: "Session" },
  { id: "message.part.updated", label: "Message" },
  { id: "tool.execute", label: "Tool Exec" },
  { id: "tool.result", label: "Tool Result" },
  { id: "file.edited", label: "File Edited" },
  { id: "serverReady", label: "Server Ready" },
  { id: "progressUpdate", label: "Progress" },
  { id: "other", label: "Other" }
] as const;

const FOLLOW_EVENT_LIMIT = 10;
const PHASE_ORDER = ["implement", "review", "patch", "qa", "docs"] as const;
const PHASE_AGENT_LABELS: Record<string, string> = {
  implement: "Artisan",
  review: "Inquisitor",
  patch: "Surgeon",
  qa: "Saboteur",
  docs: "Scribe"
};

type FeedFilterId = typeof FEED_FILTERS[number]["id"];

type LiveEvent = {
  id: string;
  ts: string;
  task: string;
  kind: "system" | "agent" | "opencode";
  category: FeedFilterId;
  label: string;
  message: string;
};

const DEFAULT_FEED_FILTERS: Record<FeedFilterId, boolean> = FEED_FILTERS.reduce(
  (acc, filter) => {
    acc[filter.id] = !["system", "agent"].includes(filter.id);
    return acc;
  },
  {} as Record<FeedFilterId, boolean>
);

const EVENT_TYPE_LABELS: Record<string, string> = {
  "server.instance.disposed": "Server Disposed",
  "global.disposed": "Global Disposed",
  "installation.updated": "Installation Updated",
  "installation.update-available": "Update Available",
  "project.updated": "Project Updated",
  "lsp.client.diagnostics": "LSP Diagnostics",
  "lsp.updated": "LSP Updated",
  "mcp.tools.changed": "MCP Tools Changed",
  "message.updated": "Message Updated",
  "message.removed": "Message Removed",
  "message.part.updated": "Message Delta",
  "message.part.removed": "Message Part Removed",
  "permission.updated": "Permission Updated",
  "permission.replied": "Permission Replied",
  "session.status": "Session Status",
  "session.idle": "Session Idle",
  "session.compacted": "Session Compacted",
  "file.edited": "File Edited",
  "todo.updated": "Todo Updated",
  "command.executed": "Command Executed",
  "session.created": "Session Created",
  "session.updated": "Session Updated",
  "session.deleted": "Session Deleted",
  "session.diff": "Session Diff",
  "session.error": "Session Error",
  "file.watcher.updated": "File Watcher",
  "vcs.branch.updated": "VCS Branch",
  "tui.prompt.append": "TUI Prompt",
  "tui.command.execute": "TUI Command",
  "tui.toast.show": "TUI Toast",
  "pty.created": "PTY Created",
  "pty.updated": "PTY Updated",
  "pty.exited": "PTY Exited",
  "pty.deleted": "PTY Deleted",
  "server.connected": "Server Connected"
};

const categorizeOpencodeType = (type: string): FeedFilterId => {
  if (type === "session.updated") return "session.updated";
  if (type === "message.part.updated" || type === "message.updated") return "message.part.updated";
  if (type === "tool.execute") return "tool.execute";
  if (type === "tool.result") return "tool.result";
  if (type === "file.edited") return "file.edited";
  if (type === "serverReady") return "serverReady";
  if (type === "progressUpdate") return "progressUpdate";
  return "other";
};

const formatTitle = (value: string) =>
  value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (match) => match.toUpperCase());

const TASK_ID_PATTERN = /\bT\d+\b/;

const extractTaskIdFromText = (value: string): string | null => {
  const match = value.match(TASK_ID_PATTERN);
  return match ? match[0] : null;
};

const readTaskId = (value: unknown, depth = 0): string | null => {
  if (depth > 4) return null;
  if (typeof value === "string") {
    return extractTaskIdFromText(value);
  }
  if (Array.isArray(value)) {
    for (const item of value) {
      const found = readTaskId(item, depth + 1);
      if (found) return found;
    }
    return null;
  }
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    for (const key of ["task_id", "taskId", "taskID", "task"]) {
      const found = readTaskId(obj[key], depth + 1);
      if (found) return found;
    }
    for (const key of ["title", "name", "label"]) {
      const found = readTaskId(obj[key], depth + 1);
      if (found) return found;
    }
    for (const entry of Object.values(obj)) {
      const found = readTaskId(entry, depth + 1);
      if (found) return found;
    }
  }
  return null;
};

const readSessionId = (value: unknown, depth = 0): string | null => {
  if (depth > 4) return null;
  if (typeof value === "string" && value.trim()) return value.trim();
  if (Array.isArray(value)) {
    for (const item of value) {
      const found = readSessionId(item, depth + 1);
      if (found) return found;
    }
    return null;
  }
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    for (const key of ["session_id", "sessionId", "sessionID"]) {
      const found = readSessionId(obj[key], depth + 1);
      if (found) return found;
    }
    if (obj.session && typeof obj.session === "object") {
      const found = readSessionId((obj.session as Record<string, unknown>).id, depth + 1);
      if (found) return found;
    }
    for (const entry of Object.values(obj)) {
      const found = readSessionId(entry, depth + 1);
      if (found) return found;
    }
  }
  return null;
};

const formatLogEvent = (value: string) => formatTitle(value.replace(/[.]+/g, " "));

const formatAgentFilterLabel = (value: string, kind: "type" | "agent" | "model") => {
  if (value === "Unknown") return "Unknown";
  if (kind === "model") return value;
  if (value.toLowerCase() === "opencode") return "OpenCode";
  return formatTitle(value);
};

const sortFilterEntries = (counts: Record<string, number>) =>
  Object.entries(counts).sort((a, b) => a[0].localeCompare(b[0]));

type OpenCodePartView = {
  id: string;
  type: string;
  role?: string | null;
  text?: string;
  raw?: string;
};

const normalizePartType = (value: string) =>
  value.replace(/[\s.-]+/g, "_").toLowerCase();

const isStructuredPart = (value: string) => {
  const normalized = normalizePartType(value);
  return (
    normalized === "step_start"
    || normalized === "step_finish"
    || normalized === "reasoning"
    || normalized === "analysis"
  );
};

const parsePartJson = (raw?: string): Record<string, unknown> | null => {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object") {
      return parsed as Record<string, unknown>;
    }
  } catch {
    return null;
  }
  return null;
};

const readStructuredText = (value: unknown): string | null => {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    const parts = value
      .map((item) => readStructuredText(item))
      .filter((item): item is string => Boolean(item));
    return parts.length ? parts.join("") : null;
  }
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    if (typeof obj.text === "string") return obj.text;
    if (typeof obj.content === "string") return obj.content;
    if (typeof obj.value === "string") return obj.value;
    if (typeof obj.delta === "string") return obj.delta;
    if (obj.delta && typeof obj.delta === "object") {
      const deltaObj = obj.delta as Record<string, unknown>;
      if (typeof deltaObj.text === "string") return deltaObj.text;
    }
    if (Array.isArray(obj.content)) {
      return readStructuredText(obj.content);
    }
  }
  return null;
};

const buildPartRows = (
  part: OpenCodePartView,
  renderValue: (value: unknown) => JSX.Element
) => {
  const data = parsePartJson(part.raw);
  if (!data) return null;
  const normalized = normalizePartType(part.type || "");
  const rows: Array<{ key: string; value: unknown }> = [];
  const addRow = (key: string, value: unknown) => {
    if (value === undefined || value === null) return;
    if (typeof value === "string" && !value.trim()) return;
    rows.push({ key, value });
  };
  const contentText =
    readStructuredText(data.content)
    ?? readStructuredText(data.text)
    ?? readStructuredText(data.delta)
    ?? readStructuredText(data.message)
    ?? readStructuredText(data);

  if (normalized === "step_start" || normalized === "step_finish") {
    addRow("step", data.step ?? data.name ?? data.title);
    addRow("status", data.status);
    addRow("summary", data.summary ?? data.description);
    addRow("tool", data.tool ?? data.action ?? data.tool_name);
    addRow("inputs", data.inputs ?? data.args ?? data.arguments);
    addRow("output", data.output ?? data.result);
    addRow("duration", data.duration_ms ?? data.duration ?? data.elapsed_ms);
    addRow("index", data.index ?? data.step_index);
    addRow("content", contentText);
  } else if (normalized === "reasoning" || normalized === "analysis") {
    addRow("summary", data.summary ?? data.title);
    addRow("reasoning", data.reasoning ?? data.analysis ?? data.text ?? contentText);
    addRow("action", data.action ?? data.tool);
    addRow("inputs", data.inputs ?? data.args ?? data.arguments);
  }

  if (!rows.length) {
    Object.entries(data).forEach(([key, value]) => {
      addRow(key, value);
    });
  }

  if (!rows.length) return null;
  return (
    <table className="table log-detail-table">
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            <td style={{ width: 160, color: "var(--muted)" }}>{row.key}</td>
            <td>{renderValue(row.value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
};

type OpenCodeLogViewProps = {
  prompt?: string;
  latestText?: string;
  parts: OpenCodePartView[];
  timedOut?: boolean;
  error?: string;
  renderValue: (value: unknown) => JSX.Element;
};

type AgentLogFilterMeta = {
  source: string;
  agent: string;
  model: string;
};

const OpenCodeLogTabs = ({
  prompt,
  latestText,
  parts,
  timedOut,
  error,
  renderValue
}: OpenCodeLogViewProps) => {
  const tabs = [
    latestText ? { id: "latest", label: "Latest Message" } : null,
    parts.length > 0 ? { id: "parts", label: `Message Parts (${parts.length})` } : null,
    prompt ? { id: "prompt", label: "Prompt" } : null
  ].filter(Boolean) as Array<{ id: "latest" | "parts" | "prompt"; label: string }>;
  const [activeTab, setActiveTab] = useState(tabs[0]?.id ?? "latest");

  useEffect(() => {
    if (!tabs.find((tab) => tab.id === activeTab) && tabs[0]) {
      setActiveTab(tabs[0].id);
    }
  }, [tabs, activeTab]);

  return (
    <div className="log-entry">
      {(timedOut || error) && (
        <div className="log-badges">
          {timedOut && <span className="badge status-pill status-blocked">Timed Out</span>}
          {error && <span className="badge status-pill status-blocked">Error</span>}
        </div>
      )}
      {error && <div className="log-message">{error}</div>}
      <div className="log-tabs">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`log-tab ${activeTab === tab.id ? "active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="log-tab-panel log-tab-panel-fill">
        {activeTab === "latest" && latestText && (
          <div className="log-markdown message-document">
            <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
              {latestText}
            </ReactMarkdown>
          </div>
        )}
        {activeTab === "prompt" && prompt && (
          <pre className="log-box">{prompt}</pre>
        )}
        {activeTab === "parts" && (
          <div className="chat-bubbles">
            {parts.map((part) => {
              const structuredTable = isStructuredPart(part.type)
                ? buildPartRows(part, renderValue)
                : null;
              return (
                <div
                  key={part.id}
                  className={`chat-bubble ${part.role === "user" ? "chat-user" : "chat-assistant"}`}
                >
                  <div className="chat-bubble-meta">
                    <span className="badge">{formatTitle(part.type)}</span>
                    {part.role && <span className="badge">{formatTitle(part.role)}</span>}
                  </div>
                  {structuredTable ? (
                    structuredTable
                  ) : part.text ? (
                    <div className="chat-bubble-text">
                      <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                        {part.text}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <pre className="log-box">{part.raw}</pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};

export default function App() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [agentLogs, setAgentLogs] = useState<Log[]>([]);
  const [opencodeEvents, setOpencodeEvents] = useState<OpencodeEvent[]>([]);
  const [status, setStatus] = useState("idle");
  const [view, setView] = useState<"overview" | "activity">("overview");
  const [error, setError] = useState<string | null>(null);
  const [errorSource, setErrorSource] = useState<"poll" | "action" | null>(null);
  const [streamConnected, setStreamConnected] = useState(false);
  const [pollConnected, setPollConnected] = useState(false);
  const [lastPollAt, setLastPollAt] = useState<number | null>(null);
  const [logFilter, setLogFilter] = useState("");
  const [agentLogFilter, setAgentLogFilter] = useState("");
  const [feedFilter, setFeedFilter] = useState("");
  const [feedFilters, setFeedFilters] = useState<Record<FeedFilterId, boolean>>(
    () => ({ ...DEFAULT_FEED_FILTERS })
  );
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});
  const [onlyAlerts, setOnlyAlerts] = useState(false);
  const [logLimit, setLogLimit] = useState(120);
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

  const parseTimestamp = (ts: string) => {
    if (!ts) return null;
    const trimmed = ts.trim();
    if (!trimmed) return null;
    if (trimmed.includes("T")) {
      return new Date(trimmed);
    }
    if (trimmed.includes(" ")) {
      return new Date(trimmed.replace(" ", "T") + "Z");
    }
    return new Date(trimmed);
  };

  const formatTimestamp = (ts: string) => {
    const date = parseTimestamp(ts);
    if (!date || Number.isNaN(date.getTime())) return ts || "-";
    return date.toLocaleString([], {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit"
    });
  };

  const formatStatusLabel = (value: string) =>
    value
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, (match) => match.toUpperCase());

  const statusClass = (value: string) => {
    const normalized = value.toLowerCase();
    if (normalized === "in_progress" || normalized === "running") return "status-running";
    if (normalized === "done" || normalized === "complete" || normalized === "completed") return "status-done";
    if (normalized === "blocked") return "status-blocked";
    if (normalized === "pending" || normalized === "retry_scheduled") return "status-pending";
    if (normalized === "stopped") return "status-blocked";
    return "status-pending";
  };

  const formatDuration = (ms: number) => {
    const totalSeconds = Math.max(0, Math.floor(ms / 1000));
    const seconds = totalSeconds % 60;
    const totalMinutes = Math.floor(totalSeconds / 60);
    const minutes = totalMinutes % 60;
    const totalHours = Math.floor(totalMinutes / 60);
    const hours = totalHours % 24;
    const days = Math.floor(totalHours / 24);
    if (days > 0) return `${days}d ${hours}h`;
    if (totalHours > 0) return `${totalHours}h ${minutes}m`;
    if (totalMinutes > 0) return `${totalMinutes}m ${seconds}s`;
    return `${seconds}s`;
  };

  async function loadTasks() {
    const res = await fetch("/api/tasks");
    setTasks(await res.json());
  }

  async function loadLogs() {
    const res = await fetch("/api/logs");
    setLogs(await res.json());
  }

  async function loadAgentLogs() {
    const res = await fetch("/api/agent-logs?limit=200");
    setAgentLogs(await res.json());
  }

  async function loadStatus() {
    const res = await fetch("/api/status");
    if (res.status === 404) {
      return;
    }
    if (!res.ok) {
      throw new Error(res.statusText || "Failed to load status");
    }
    const payload = (await res.json()) as { status?: string };
    if (payload?.status) {
      setStatus(payload.status);
    }
  }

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
    setOpencodeEvents([]);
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
    setView("activity");
    setAgentLogFilter(taskId);
    setOnlyAlerts(false);
    requestAnimationFrame(() => {
      document.getElementById("agent-logs")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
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

  const renderTaskList = (value: unknown, emptyLabel = "None") => {
    const items = Array.isArray(value) ? value : [];
    if (!items.length) {
      return <span className="muted">{emptyLabel}</span>;
    }
    return (
      <div className="task-pill-row">
        {items.map((item, index) => (
          <span className="task-pill" key={`${String(item)}-${index}`}>
            {String(item)}
          </span>
        ))}
      </div>
    );
  };

  const formatTaskTabLabel = (task: Task) => {
    const title = task.payload?.title || "Untitled";
    const base = `${task.id} — ${title}`;
    if (base.length <= 40) return base;
    return `${base.slice(0, 37)}...`;
  };

  const clearStream = () => {
    setOpencodeEvents([]);
  };

  useEffect(() => {
    let active = true;
    const tick = async () => {
      try {
        await Promise.all([loadTasks(), loadLogs(), loadAgentLogs(), loadStatus()]);
        if (!active) return;
        setLastPollAt(Date.now());
        setPollConnected(true);
        if (errorSource === "poll") {
          setError(null);
          setErrorSource(null);
        }
      } catch (err) {
        if (!active) return;
        setPollConnected(false);
        setError(err instanceof Error ? err.message : String(err));
        setErrorSource("poll");
      }
    };
    tick();
    const id = setInterval(tick, POLL_MS);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [errorSource]);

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
      let parsed: unknown = null;
      try {
        parsed = JSON.parse(normalized.raw);
      } catch {
        parsed = null;
      }

      const seq = sequence++;
      setOpencodeEvents((prev) => {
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
        setStreamConnected(true);
      };
      source.onmessage = (event) => {
        setStreamConnected(true);
        pushEvent(event.data, "message");
      };
      source.onerror = () => {
        if (source) {
          source.close();
          source = null;
        }
        setStreamConnected(false);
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
      setStreamConnected(false);
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
    };
  }, []);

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
            "response.output_text.done",
            "content_block_delta"
          ].includes(event.type)
        )
        .map((event) => ({
          id: `opencode-${event.id}`,
          ts: event.ts,
          task: "-",
        kind: "opencode",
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
    const ordered = filtered.sort((a, b) => toEpoch(a.ts) - toEpoch(b.ts));
    if (!followFeed) return ordered;
    const opencode = ordered.filter((event) => event.kind === "opencode");
    const other = ordered.filter((event) => event.kind !== "opencode");
    const opencodeTail = opencode.slice(-FOLLOW_EVENT_LIMIT);
    const remaining = Math.max(0, FOLLOW_EVENT_LIMIT - opencodeTail.length);
    const otherTail = other.slice(-remaining);
    return [...opencodeTail, ...otherTail].sort((a, b) => toEpoch(a.ts) - toEpoch(b.ts));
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
        || event.type === "response.output_text.done"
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


  const renderValue = (value: unknown) => {
    if (value === null || value === undefined) {
      return <span className="square-tag">None</span>;
    }
    if (typeof value === "boolean") {
      return (
        <span
          className="square-tag"
          style={{
            borderColor: value ? "#34d399" : "#f87171",
            color: value ? "#86efac" : "#fecaca"
          }}
        >
          {value ? "True" : "False"}
        </span>
      );
    }
    if (typeof value === "number") {
      return (
        <span className="square-tag" style={{ borderColor: "#60a5fa", color: "#bfdbfe" }}>
          {value}
        </span>
      );
    }
    if (typeof value === "string") {
      return (
        <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#e2e8f0" }}>
          {value.replace(/\\n/g, "\n")}
        </pre>
      );
    }
    if (Array.isArray(value)) {
      return (
        <div style={{ display: "grid", gap: 6 }}>
          <span
            className="square-tag"
            style={{ borderColor: "#c084fc", color: "#e9d5ff" }}
          >
            Array · {value.length}
          </span>
          <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#e9d5ff" }}>
            {JSON.stringify(value.slice(0, 5), null, 2)}
            {value.length > 5 ? "\n…" : ""}
          </pre>
        </div>
      );
    }
    if (typeof value === "object") {
      const entries = Object.entries(value as Record<string, unknown>);
      return (
        <div style={{ display: "grid", gap: 6 }}>
          <span
            className="square-tag"
            style={{ borderColor: "#38bdf8", color: "#bae6fd" }}
          >
            Object · {entries.length} keys
          </span>
          <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#bae6fd" }}>
            {JSON.stringify(value, null, 2)}
          </pre>
        </div>
      );
    }
    return <span className="square-tag">Unknown</span>;
  };

  const renderSystemLogMessage = (log: Log, options?: { showTaskBadge?: boolean }) => {
    const showTaskBadge = options?.showTaskBadge !== false;
    const parsedResult = tryParseJson(log.message);
    if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
      return <pre className="log-box">{log.message}</pre>;
    }
    const data = parsedResult.value as Record<string, unknown>;
    const event = typeof data.event === "string" ? data.event : null;
    const phase = typeof data.phase === "string" ? data.phase : null;
    const step = typeof data.step === "string" ? data.step : null;
    const task = typeof data.task_id === "string" ? data.task_id : log.task_id ?? null;
    const message = typeof data.message === "string" ? data.message : null;
    const entries = Object.entries(data).filter(
      ([key]) => !["event", "phase", "step", "task_id", "message"].includes(key)
    );
    const renderSystemValue = (key: string, value: unknown) => {
      if (key === "status" && typeof value === "string") {
        const label = formatStatusLabel(value);
        const lower = value.toLowerCase();
        const isQa = (phase || "").toLowerCase() === "qa";
        if (isQa && (lower === "pass" || lower === "fail")) {
          return (
            <span className={`status-value ${lower === "pass" ? "qa-pass" : "qa-fail"}`}>
              {label}
            </span>
          );
        }
        return <span className="status-value">{label}</span>;
      }
      return renderValue(value);
    };

    return (
      <div className="log-entry">
        {(event || phase || step || (task && showTaskBadge)) && (
          <div className="system-log-heading">
            <div className="system-log-title">{event ? formatLogEvent(event) : "System Event"}</div>
            <div className="system-log-subtitle">
              {phase && <span>{formatTitle(phase)}</span>}
              {!phase && step && <span>{formatTitle(step)}</span>}
              {task && showTaskBadge && <span>Task {task}</span>}
            </div>
          </div>
        )}
        {message && <div className="log-message">{message}</div>}
        {entries.length > 0 && (
          <table className="table log-detail-table">
            <tbody>
              {entries.map(([key, value]) => (
                <tr key={key}>
                  <td className="log-detail-key">{key}</td>
                  <td>{renderSystemValue(key, value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    );
  };

  const renderAgentLogMessage = (log: Log) => {
    const parsedResult = tryParseJson(log.message);
    if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
      return <pre className="log-box">{log.message}</pre>;
    }
    const data = parsedResult.value as Record<string, unknown>;
    const isOpencode =
      typeof data.status === "string"
      || typeof data.agent === "string"
      || typeof data.prompt === "string"
      || typeof data.latest_message === "object"
      || typeof data.response === "object";

    if (!isOpencode) {
      const entries = Object.entries(data);
      return (
        <table className="table log-detail-table">
          <tbody>
            {entries.map(([key, value]) => (
              <tr key={key}>
                <td className="log-detail-key">{key}</td>
                <td>{renderValue(value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      );
    }

    const response = (data.response && typeof data.response === "object")
      ? (data.response as Record<string, unknown>)
      : null;
    const latestMessage = (data.latest_message && typeof data.latest_message === "object")
      ? (data.latest_message as Record<string, unknown>)
      : null;
    const prompt = typeof data.prompt === "string" ? data.prompt : "";
    const readPartText = (value: unknown): string | null => {
      if (typeof value === "string") return value;
      if (Array.isArray(value)) {
        const parts = value.map(readPartText).filter(Boolean) as string[];
        return parts.length ? parts.join("") : null;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        const partType = typeof obj.type === "string" ? obj.type : "";
        if (partType && !partType.includes("text")) return null;
        if (typeof obj.text === "string") return obj.text;
        if (typeof obj.content === "string") return obj.content;
        if (typeof obj.value === "string") return obj.value;
        if (typeof obj.delta === "string") return obj.delta;
        if (obj.delta && typeof obj.delta === "object") {
          const deltaObj = obj.delta as Record<string, unknown>;
          if (typeof deltaObj.text === "string") return deltaObj.text;
        }
        if (Array.isArray(obj.content)) {
          return readPartText(obj.content);
        }
      }
      return null;
    };
    const partsRaw = Array.isArray(response?.parts) ? (response?.parts as Array<Record<string, unknown>>) : [];
    const parts: OpenCodePartView[] = partsRaw.map((part, index) => {
      const id = typeof part.id === "string" ? part.id : `part-${index}`;
      const type = typeof part.type === "string" ? part.type : "part";
      const role =
        typeof part.role === "string"
          ? part.role
          : (response?.info && typeof response.info === "object"
            ? (response.info as Record<string, unknown>).role as string | undefined
            : undefined);
      const text = readPartText(part) ?? undefined;
      const raw = text && !isStructuredPart(type) ? undefined : JSON.stringify(part, null, 2);
      return { id, type, role: role ?? null, text, raw };
    });
    const latestText =
      typeof latestMessage?.text === "string"
        ? latestMessage.text
        : "";
    const timedOut = Boolean(data.timed_out);
    const error = typeof data.error === "string" ? data.error : "";

    return (
      <OpenCodeLogTabs
        prompt={prompt || undefined}
        latestText={latestText || undefined}
        parts={parts}
        timedOut={timedOut}
        error={error || undefined}
        renderValue={renderValue}
      />
    );
  };

  const getAgentLogTokenSummary = (log: Log) => {
    const parsedResult = tryParseJson(log.message);
    if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") return null;
    const data = parsedResult.value as Record<string, unknown>;
    const response = (data.response && typeof data.response === "object")
      ? (data.response as Record<string, unknown>)
      : null;
    const tokensObj =
      (response?.info && typeof response.info === "object"
        ? (response.info as Record<string, unknown>).tokens
        : null)
      || (response?.tokens as Record<string, unknown> | null)
      || null;
    if (!tokensObj || typeof tokensObj !== "object") return null;
    const input = (tokensObj as Record<string, unknown>).input ?? (tokensObj as Record<string, unknown>).prompt;
    const output = (tokensObj as Record<string, unknown>).output ?? (tokensObj as Record<string, unknown>).completion;
    const hasInput = input !== undefined && input !== null;
    const hasOutput = output !== undefined && output !== null;
    if (!hasInput && !hasOutput) return null;
    return {
      input: hasInput ? input : null,
      output: hasOutput ? output : null
    };
  };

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

  const getAgentLogFilterMeta = (log: Log): AgentLogFilterMeta => {
    const parsedResult = tryParseJson(log.message);
    const defaultSource = log.source || "agent";
    if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
      return { source: defaultSource, agent: "Unknown", model: "Unknown" };
    }
    const data = parsedResult.value as Record<string, unknown>;
    const isOpencode =
      typeof data.status === "string"
      || typeof data.agent === "string"
      || typeof data.prompt === "string"
      || typeof data.latest_message === "object"
      || typeof data.response === "object";
    const response = (data.response && typeof data.response === "object")
      ? (data.response as Record<string, unknown>)
      : null;
    const agentName = (typeof data.agent === "string" && data.agent)
      || (typeof response?.info === "object" && response?.info
        ? ((response.info as Record<string, unknown>).agent as string | undefined)
        : "")
      || "";
    const model = (data.model && typeof data.model === "object") ? (data.model as Record<string, unknown>) : null;
    const providerId = typeof model?.providerID === "string" ? model.providerID : null;
    const modelId = typeof model?.modelID === "string" ? model.modelID : null;
    const modelKey = providerId && modelId ? `${providerId}/${modelId}` : (modelId || providerId || "");
    const source = isOpencode ? "opencode" : (log.source || "agent");
    return {
      source,
      agent: agentName || "Unknown",
      model: modelKey || "Unknown"
    };
  };

  const extractSummary = (message: string) => {
    const tryParse = (value: string) => {
      try {
        return JSON.parse(value);
      } catch {
        return null;
      }
    };
    const parsed = tryParse(message);
    if (parsed && typeof parsed === "object") {
      const asAny = parsed as Record<string, unknown>;
      const latest = asAny.latest_message as { text?: string } | undefined;
      if (latest?.text && typeof latest.text === "string") {
        return latest.text.trim();
      }
      const error = asAny.error;
      if (typeof error === "string" && error.trim()) {
        return error.trim();
      }
      const messageValue = asAny.message;
      if (typeof messageValue === "string" && messageValue.trim()) {
        return messageValue.trim();
      }
    }
    return message.trim();
  };

  const tryParseJson = (raw: string) => {
    const safeParse = (value: string) => {
      try {
        return JSON.parse(value);
      } catch {
        return null;
      }
    };

    const unwrapStringJson = (value: unknown) => {
      if (typeof value === "string") {
        const trimmed = value.trim();
        if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
          const nested = safeParse(trimmed);
          if (nested !== null) return nested;
        }
      }
      return value;
    };

    const direct = safeParse(raw);
    if (direct !== null) {
      return { value: unwrapStringJson(direct), prefix: "", suffix: "" };
    }

    const trimmed = raw.trim();
    const startIdx = trimmed.search(/[\[{]/);
    if (startIdx >= 0) {
      const prefix = trimmed.slice(0, startIdx).trim();
      const candidate = trimmed.slice(startIdx);
      let parsed = safeParse(candidate);
      let suffix = "";
      if (parsed === null) {
        const lastBrace = Math.max(candidate.lastIndexOf("}"), candidate.lastIndexOf("]"));
        if (lastBrace > 0) {
          const slice = candidate.slice(0, lastBrace + 1);
          parsed = safeParse(slice);
          suffix = candidate.slice(lastBrace + 1).trim();
        }
      }
      if (parsed !== null) {
        return { value: unwrapStringJson(parsed), prefix, suffix };
      }
    }

    return null;
  };

  const formatLiveMessage = (raw: string) => {
    const parsedResult = tryParseJson(raw);
    if (!parsedResult) {
      const text = raw.replace(/\\n/g, "\n");
      return (
        <pre style={{ margin: 0, whiteSpace: "pre-wrap" }}>
          {text}
        </pre>
      );
    }

    const parsed = parsedResult.value;
    const prefix = parsedResult.prefix;
    const suffix = parsedResult.suffix;

    if (parsed && typeof parsed === "object") {
      const type = (parsed as { type?: string; payload?: { type?: string } }).type
        ?? (parsed as { payload?: { type?: string } }).payload?.type;
      if (type) {
        const label = EVENT_TYPE_LABELS[type] || type;
        const propsValue = (parsed as { properties?: unknown }).properties
          ?? (parsed as { payload?: { properties?: unknown } }).payload?.properties
          ?? {};
        let props = (propsValue && typeof propsValue === "object")
          ? (propsValue as Record<string, unknown>)
          : { value: propsValue };
        if (prefix) props = { prefix, ...props };
        if (suffix) props = { ...props, suffix };
        const typeColor = type.includes("error")
          ? "#f87171"
          : type.includes("command")
          ? "#fbbf24"
          : type.includes("file")
          ? "#38bdf8"
          : type.includes("session")
          ? "#34d399"
          : "#a78bfa";
        return (
          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span className="badge">Event</span>
              <span className="badge" style={{ borderColor: typeColor, color: typeColor }}>
                {label}
              </span>
            </div>
            <table className="table">
              <tbody>
                {Object.entries(props).map(([key, value]) => (
                  <tr key={key}>
                    <td style={{ width: 160, color: "var(--muted)" }}>{key}</td>
                    <td>{renderValue(value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      }
    }

    const rows = (() => {
      if (parsed && typeof parsed === "object") {
        return Object.entries(parsed as Record<string, unknown>).map(([key, value]) => ({
          key,
          value
        }));
      }
      return [{ key: "value", value: parsed }];
    })();

    if (prefix || suffix) {
      if (prefix) rows.unshift({ key: "prefix", value: prefix });
      if (suffix) rows.push({ key: "suffix", value: suffix });
    }

    return (
      <table className="table" style={{ marginTop: 4 }}>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
            <td className="log-detail-key">{row.key}</td>
            <td>{renderValue(row.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  };

  const messageDeltaEvents = useMemo(() => {
    const messageTypes = new Set([
      "message.updated",
      "message.part.updated",
      "response.output_text.delta",
      "response.output_text.done",
      "content_block_delta"
    ]);
    return [...opencodeEvents]
      .filter((event) => messageTypes.has(event.type))
      .sort((a, b) => {
        const aSeq = typeof a.seq === "number" ? a.seq : 0;
        const bSeq = typeof b.seq === "number" ? b.seq : 0;
        if (aSeq !== bSeq) return aSeq - bSeq;
        return 0;
      });
  }, [opencodeEvents]);

  const runningTasks = useMemo(
    () => tasks.filter((task) =>
      task.status === "in_progress" || task.current_phase_status === "in_progress"
    ),
    [tasks]
  );
  const runningTaskIds = useMemo(() => runningTasks.map((task) => task.id), [runningTasks]);
  const [messageTaskTab, setMessageTaskTab] = useState<string>("all");

  useEffect(() => {
    if (messageTaskTab !== "all" && !runningTaskIds.includes(messageTaskTab)) {
      setMessageTaskTab("all");
    }
  }, [messageTaskTab, runningTaskIds]);

  const sessionTaskMap = useMemo(() => {
    const map = new Map<string, string>();
    opencodeEvents.forEach((event) => {
      const parsed = tryParseJson(event.raw)?.value;
      if (!parsed || typeof parsed !== "object") return;
      const taskId = readTaskId(parsed);
      const sessionId = readSessionId(parsed);
      if (taskId && sessionId) {
        map.set(sessionId, taskId);
      }
    });
    return map;
  }, [opencodeEvents]);

  const resolveEventTaskId = (event: OpencodeEvent) => {
    const parsed = tryParseJson(event.raw)?.value;
    if (!parsed || typeof parsed !== "object") return null;
    const direct = readTaskId(parsed);
    if (direct) return direct;
    const sessionId = readSessionId(parsed);
    if (sessionId) return sessionTaskMap.get(sessionId) ?? null;
    return null;
  };

  const eventTaskIdMap = useMemo(() => {
    const map = new Map<string, string>();
    messageDeltaEvents.forEach((event) => {
      const taskId = resolveEventTaskId(event);
      if (taskId) {
        map.set(event.id, taskId);
      }
    });
    return map;
  }, [messageDeltaEvents, sessionTaskMap]);

  const filteredMessageDeltaEvents = useMemo(() => {
    if (messageTaskTab === "all") return messageDeltaEvents;
    return messageDeltaEvents.filter((event) => eventTaskIdMap.get(event.id) === messageTaskTab);
  }, [messageDeltaEvents, messageTaskTab, eventTaskIdMap]);

  const messageTaskCounts = useMemo(() => {
    const counts: Record<string, number> = { all: messageDeltaEvents.length };
    runningTaskIds.forEach((id) => {
      counts[id] = 0;
    });
    messageDeltaEvents.forEach((event) => {
      const taskId = eventTaskIdMap.get(event.id);
      if (taskId && taskId in counts) {
        counts[taskId] += 1;
      }
    });
    return counts;
  }, [messageDeltaEvents, runningTaskIds, eventTaskIdMap]);

  const extractMessageDelta = (event: OpencodeEvent) => {
    const parsedResult = tryParseJson(event.raw);
    const payload = parsedResult?.value;
    const base =
      payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
    const payloadObj = (base.payload && typeof base.payload === "object")
      ? (base.payload as Record<string, unknown>)
      : {};
    const props =
      (base.properties as Record<string, unknown> | undefined)
      ?? (payloadObj.properties as Record<string, unknown> | undefined)
      ?? payloadObj
      ?? base;
    const partObj =
      (props as Record<string, unknown>).part
      ?? (payloadObj as Record<string, unknown>).part
      ?? (base as Record<string, unknown>).part;

    const readMessageId = (value: unknown): string | null => {
      if (typeof value === "string" && value.trim()) return value.trim();
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of [
          "message_id",
          "messageId",
          "messageID",
          "item_id",
          "itemId",
          "response_id",
          "responseId",
          "responseID",
          "output_id",
          "outputId",
          "run_id",
          "runId",
          "conversation_id",
          "conversationId"
        ]) {
          const got = readMessageId(obj[key]);
          if (got) return got;
        }
      }
      return null;
    };

    const readPartId = (value: unknown): string | null => {
      if (typeof value === "string" && value.trim()) return value.trim();
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of ["part_id", "partId", "partID", "content_id", "contentId", "id"]) {
          const got = readPartId(obj[key]);
          if (got) return got;
        }
      }
      return null;
    };

    const readSessionId = (value: unknown): string | null => {
      if (typeof value === "string" && value.trim()) return value.trim();
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of ["session_id", "sessionId", "sessionID"]) {
          const got = readSessionId(obj[key]);
          if (got) return got;
        }
      }
      return null;
    };

    const readIndex = (value: unknown): number | null => {
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim()) {
        const num = Number(value);
        if (Number.isFinite(num)) return num;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of ["content_index", "contentIndex", "index", "part_index", "partIndex"]) {
          const got = readIndex(obj[key]);
          if (got !== null) return got;
        }
      }
      return null;
    };

    const readTextFromPart = (value: unknown): string | null => {
      if (typeof value === "string") return value;
      if (Array.isArray(value)) {
        const parts = value
          .map((item) => readTextFromPart(item))
          .filter((item): item is string => Boolean(item));
        return parts.length ? parts.join("") : null;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        const partType = typeof obj.type === "string" ? obj.type : "";
        if (partType && !partType.includes("text")) return null;
        if (typeof obj.text === "string") return obj.text;
        if (typeof obj.delta === "string") return obj.delta;
        if (typeof obj.value === "string") return obj.value;
        if (obj.delta && typeof obj.delta === "object") {
          const deltaObj = obj.delta as Record<string, unknown>;
          if (typeof deltaObj.text === "string") return deltaObj.text;
        }
        if (Array.isArray(obj.content)) {
          return readTextFromPart(obj.content);
        }
      }
      return null;
    };

    const messageId =
      readMessageId(partObj)
      ?? readMessageId((props as Record<string, unknown>).message)
      ?? readMessageId((payloadObj as Record<string, unknown>).message)
      ?? readMessageId(payloadObj)
      ?? readMessageId(base)
      ?? (readSessionId(partObj) ? `session:${readSessionId(partObj)}` : null)
      ?? (readSessionId(payloadObj) ? `session:${readSessionId(payloadObj)}` : null)
      ?? (readSessionId(base) ? `session:${readSessionId(base)}` : null)
      ?? event.id;

    const partId =
      readPartId(partObj)
      ?? readPartId((props as Record<string, unknown>).content_part)
      ?? readPartId((props as Record<string, unknown>).contentPart)
      ?? readPartId((payloadObj as Record<string, unknown>).part)
      ?? null;

    const partIndex =
      readIndex(props)
      ?? readIndex(partObj)
      ?? readIndex(payloadObj)
      ?? readIndex((payloadObj as Record<string, unknown>).part)
      ?? readIndex(base)
      ?? null;

    let mode: "append" | "replace" = "append";
    let deltaText: string | null = null;

    const deltaValue =
      (props as Record<string, unknown>).delta
      ?? (partObj as Record<string, unknown> | undefined)?.delta
      ?? (payloadObj as Record<string, unknown>).delta
      ?? (base as Record<string, unknown>).delta;
    const deltaFromDelta = readTextFromPart(deltaValue);
    if (deltaFromDelta) {
      deltaText = deltaFromDelta;
    }

    if (!deltaText) {
      const contentText =
        readTextFromPart((props as Record<string, unknown>).content)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).content)
        ?? readTextFromPart(partObj)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).part)
        ?? readTextFromPart((props as Record<string, unknown>).text)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).text);
      if (contentText) {
        deltaText = contentText;
        mode = "replace";
      }
    }

    if (!deltaText) return null;

    const partKey = partId ?? (partIndex !== null ? `index:${partIndex}` : "content:0");
    return { messageId, partKey, partIndex, deltaText, mode };
  };

  const messageThreads = useMemo(() => {
    const map = new Map<
      string,
      {
        id: string;
        updatedAt: string;
        firstAt: string;
        firstSeq: number;
        updatedSeq: number;
        chunks: number;
        parts: Map<string, { key: string; index: number | null; text: string; order: number; lastSeq: number }>;
        nextOrder: number;
      }
    >();
    const normalizeStreamingText = (text: string) => {
      if (!text) return text;
      const lines = text.split(/\r?\n/);
      while (lines.length && !lines[lines.length - 1].trim()) {
        lines.pop();
      }
      const paragraphs: string[] = [];
      let current: string[] = [];
      let inCodeBlock = false;
      const flush = () => {
        if (current.length) {
          paragraphs.push(current.join(" "));
          current = [];
        }
      };
      const isStructural = (value: string) =>
        /^(\s*[-*+]\s+|\s*\d+\.\s+|\s*>|\s*#{1,6}\s+|\s*\|)/.test(value);

      for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed.startsWith("```")) {
          flush();
          paragraphs.push(line);
          inCodeBlock = !inCodeBlock;
          continue;
        }
        if (inCodeBlock) {
          paragraphs.push(line);
          continue;
        }
        if (!trimmed) {
          flush();
          paragraphs.push("");
          continue;
        }
        if (isStructural(trimmed)) {
          flush();
          paragraphs.push(line);
          continue;
        }
        current.push(trimmed);
      }
      flush();
      return paragraphs.join("\n");
    };
    const applyDelta = (prev: string, incoming: string, mode: "append" | "replace") => {
      if (mode === "replace") return incoming;
      if (!prev) return incoming;
      if (incoming.startsWith(prev)) return incoming;
      if (prev.endsWith(incoming)) return prev;
      const maxOverlap = Math.min(prev.length, incoming.length);
      for (let i = maxOverlap; i > 0; i -= 1) {
        if (prev.slice(-i) === incoming.slice(0, i)) {
          return prev + incoming.slice(i);
        }
      }
      return prev + incoming;
    };
    for (const event of filteredMessageDeltaEvents) {
      const delta = extractMessageDelta(event);
      if (!delta) continue;
      const seq = typeof event.seq === "number" ? event.seq : 0;
      const existing = map.get(delta.messageId) ?? {
        id: delta.messageId,
        updatedAt: event.ts,
        firstAt: event.ts,
        firstSeq: seq,
        updatedSeq: seq,
        chunks: 0,
        parts: new Map(),
        nextOrder: 0
      };
      const part = existing.parts.get(delta.partKey) ?? {
        key: delta.partKey,
        index: delta.partIndex ?? null,
        text: "",
        order: existing.nextOrder++,
        lastSeq: -1
      };
      if (seq < part.lastSeq) {
        continue;
      }
      part.text = applyDelta(part.text, delta.deltaText, delta.mode);
      part.lastSeq = seq;
      existing.parts.set(delta.partKey, part);
      existing.updatedAt = event.ts;
      existing.updatedSeq = Math.max(existing.updatedSeq, seq);
      existing.chunks += 1;
      map.set(delta.messageId, existing);
    }
    return Array.from(map.values())
      .map((thread) => {
        const parts = Array.from(thread.parts.values()).sort((a, b) => {
          if (a.index !== null && b.index !== null) return a.index - b.index;
          if (a.index !== null) return -1;
          if (b.index !== null) return 1;
          return a.order - b.order;
        });
        const text = normalizeStreamingText(parts.map((part) => part.text).join(""));
        return { ...thread, text };
      })
      .sort((a, b) => {
        return a.firstSeq - b.firstSeq;
      });
  }, [filteredMessageDeltaEvents]);

  useEffect(() => {
    if (!followMessages) return;
    const node = messageFeedRef.current;
    if (!node) return;
    requestAnimationFrame(() => {
      node.scrollTop = node.scrollHeight;
    });
  }, [followMessages, messageThreads]);

  const filteredLogs = useMemo(() => {
    const needle = logFilter.trim().toLowerCase();
    const base = onlyAlerts
      ? logs.filter((l) => ["warn", "error"].includes((l.level || "").toLowerCase()))
      : logs;
    if (!needle) return base;
    return base.filter((l) =>
      `${l.ts} ${l.task_id ?? ""} ${l.level ?? ""} ${l.message}`.toLowerCase().includes(needle)
    );
  }, [logs, logFilter, onlyAlerts]);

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
    () => [...filteredAgentLogs].slice(0, agentLogLimit).reverse(),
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
        .sort((a, b) => toEpoch(a.ts) - toEpoch(b.ts));
      const significantLog = [...logsForTask].reverse().find((log) => {
        const summary = extractSummary(log.message);
        return summary.length >= 120;
      });
      const latestLog = logsForTask[logsForTask.length - 1];
      const summaryLog = significantLog || latestLog;
      const summary = summaryLog ? extractSummary(summaryLog.message) : "No agent output yet.";
      const startedAt = logsForTask[0]?.ts || "";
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

  useEffect(() => {
    if (!followFeed) return;
    const node = liveFeedRef.current;
    if (!node) return;
    requestAnimationFrame(() => {
      node.scrollTop = node.scrollHeight;
    });
  }, [followFeed, filteredLiveEvents]);

  useEffect(() => {
    if (!followFeed) return;
    if (liveFeedRef.current) {
      liveFeedRef.current.scrollTop = liveFeedRef.current.scrollHeight;
    }
  }, [followFeed]);

  useEffect(() => {
    if (!followMessages) return;
    if (messageFeedRef.current) {
      messageFeedRef.current.scrollTop = messageFeedRef.current.scrollHeight;
    }
  }, [followMessages]);

  useEffect(() => {
    if (!followAgentLogs) return;
    if (agentLogsRef.current) {
      agentLogsRef.current.scrollTop = agentLogsRef.current.scrollHeight;
    }
  }, [followAgentLogs]);

  useEffect(() => {
    const node = agentLogsRef.current;
    if (!node) return;
    if (!followAgentLogs) return;
    requestAnimationFrame(() => {
      node.scrollTop = node.scrollHeight;
    });
  }, [orderedAgentLogs, followAgentLogs]);

  return (
    <div className="app">
      <header className="header">
        <div className="title">
          <span>Orchestra Control</span>
          <h1>Agent Orchestration Console</h1>
        </div>
        <div className={`status-pill header-status ${orchestrationStatus.tone}`}>
          <span className="dot" />
          <span>Status: {orchestrationStatus.label}</span>
          {orchestrationStatus.detail && (
            <span className="status-detail">{orchestrationStatus.detail}</span>
          )}
        </div>
      </header>

      <section className="stats">
        <div className="stats-row">
          {[
            { label: "Total", value: stats.total, className: "stat-total" },
            { label: "Pending", value: stats.pending, className: "status-pending" },
            { label: "Running", value: stats.running, className: "status-running" },
            { label: "Done", value: stats.done, className: "status-done" },
            { label: "Retry", value: stats.retry, className: "status-pending" },
            { label: "Stopped", value: stats.stopped, className: "status-blocked" },
            {
              label: "Tokens",
              value: tokenTotals.total,
              className: "stat-tokens",
              title: `In ${tokenTotals.input} · Out ${tokenTotals.output}`
            }
          ].map((item) => (
            <div className={`stat-chip ${item.className}`} key={item.label} title={item.title}>
              <span>{item.label}</span>
              <strong>{item.value}</strong>
            </div>
          ))}
        </div>
        <div className="stats-bar" aria-label="Task distribution">
          {[
            { key: "pending", value: stats.pending, className: "segment-pending" },
            { key: "running", value: stats.running, className: "segment-running" },
            { key: "done", value: stats.done, className: "segment-done" },
            { key: "retry", value: stats.retry, className: "segment-retry" },
            { key: "stopped", value: stats.stopped, className: "segment-stopped" }
          ].map((segment) => {
            const total = Math.max(stats.total, 1);
            const width = (segment.value / total) * 100;
            return (
              <span
                key={segment.key}
                className={`stats-segment ${segment.className}`}
                style={{ width: `${width}%` }}
                title={`${segment.key}: ${segment.value}`}
              />
            );
          })}
        </div>
      </section>

      {stats.blocked > 0 && (
        <div className="notice">
          {stats.blocked} task(s) blocked. Inspect Agent Logs for errors.
        </div>
      )}
      {error && <div className="notice error">{error}</div>}

      <section className="controls">
        <div className="toggle">
          <button
            className={view === "overview" ? "active" : undefined}
            onClick={() => setView("overview")}
          >
            Task Board
          </button>
          <button
            className={view === "activity" ? "active" : undefined}
            onClick={() => setView("activity")}
          >
            Activity
          </button>
        </div>
        {view === "activity" && (
          <div className="page-nav">
            <button className="chip" type="button" onClick={() => scrollToSection("system-logs")}>
              System Logs
            </button>
            <button className="chip" type="button" onClick={() => scrollToSection("agent-logs")}>
              Agent Logs
            </button>
            <button className="chip" type="button" onClick={() => scrollToSection("activity-stream")}>
              Activity Stream
            </button>
          </div>
        )}
        <div className="actions">
          <button
            className={status === "running" || status === "starting" ? "stop" : "start"}
            onClick={toggleRun}
          >
            {status === "paused"
              ? "Resume"
              : (status === "running" || status === "starting" ? "Stop" : "Start")}
          </button>
          <button
            className="pause"
            onClick={pause}
            disabled={status !== "running"}
          >
            Pause
          </button>
          <button className="reset" onClick={resetStore}>
            Reset Store
          </button>
        </div>
      </section>

      {view === "overview" && (
        <section className="panel">
          <h2>Task Board</h2>
          <div className="active-task-window">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <h3>Active Tasks</h3>
              <span className="badge">{activeTaskCards.length}</span>
            </div>
            {activeTaskCards.length === 0 ? (
              <div className="notice" style={{ marginTop: 10 }}>
                No active tasks right now.
              </div>
            ) : (
              <div className="active-task-grid">
                {activeTaskCards.map((task) => (
                  <div className="active-task-card" key={task.id}>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                      <span
                        className={`badge status-pill ${
                          task.phaseStatus === "blocked"
                            ? "status-blocked"
                            : task.phaseStatus === "done"
                            ? "status-done"
                            : "status-running"
                        }`}
                      >
                        {task.phaseStatus === "blocked" ? "blocked" : task.phaseStatus === "done" ? "done" : "in progress"}
                      </span>
                      <span className="badge status-pill status-phase">{task.agent}</span>
                    </div>
                    <div style={{ fontWeight: 600 }}>
                      {task.id} — {task.title}
                    </div>
                    <div className="task-meta">
                      {task.lastUpdatedAt ? (
                        <>
                          <span>Updated {task.lastUpdatedAgo} ago</span>
                          {task.elapsed && <span>• Elapsed {task.elapsed}</span>}
                        </>
                      ) : (
                        <span>Awaiting output</span>
                      )}
                      <button
                        className="link-button"
                        type="button"
                        onClick={() => viewLogsForTask(task.id)}
                      >
                        View logs
                      </button>
                    </div>
                    <div className="progress-bar" aria-label={`Progress ${task.progress}%`}>
                      <div
                        className={`progress-fill ${
                          task.phaseStatus === "blocked"
                            ? "progress-blocked"
                            : task.phaseStatus === "done"
                            ? "progress-done"
                            : "progress-running"
                        }`}
                        style={{ width: `${task.progress}%` }}
                      />
                    </div>
                    <div className="summary-snippet">
                      {task.summary}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="task-list-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>Task</th>
                  <th>Status</th>
                  <th>Depends On</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map((t) => {
                  const payload = t.payload || {};
                  const expanded = Boolean(expandedTasks[t.id]);
                  const acceptance = Array.isArray((payload as any).acceptance_criteria)
                    ? (payload as any).acceptance_criteria
                    : [];
                  return (
                    <Fragment key={t.id}>
                      <tr>
                        <td>
                          <button
                            className="task-title-button"
                            type="button"
                            onClick={() => toggleTaskDetails(t.id)}
                            aria-expanded={expanded}
                          >
                            <span className="task-title-text">
                              {t.id} — {(payload as any).title || "Untitled"}
                            </span>
                            <span className="task-title-caret">
                              {expanded ? "-" : "+"}
                            </span>
                          </button>
                        </td>
                        <td className="task-status-cell">
                          <div style={{ display: "grid", gap: 4 }}>
                            {(() => {
                              const isRunning =
                                t.status === "in_progress" || t.current_phase_status === "in_progress";
                              const label = isRunning
                                ? (t.current_phase ? formatTitle(t.current_phase) : "In Progress")
                                : formatStatusLabel(t.status || "unknown");
                              return (
                                <span className={`badge status-pill ${statusClass(t.status || "pending")}`}>
                                  {label}
                                </span>
                              );
                            })()}
                            {t.retry_at && t.status === "retry_scheduled" && (
                              <span style={{ color: "var(--muted)", fontSize: 12 }}>
                                retry at {formatTimestamp(t.retry_at)}
                              </span>
                            )}
                            {t.blocked_reason && (
                              <span style={{ color: "var(--muted)", fontSize: 12 }}>
                                {t.blocked_reason}
                              </span>
                            )}
                            {(t.status === "blocked" || t.status === "retry_scheduled") && (
                              <button
                                className="action-button"
                                type="button"
                                onClick={() => retryTask(t.id)}
                              >
                                Retry
                              </button>
                            )}
                          </div>
                        </td>
                        <td>{(t.depends_on || []).join(", ") || "-"}</td>
                      </tr>
                      {expanded && (
                        <tr className="task-details-row">
                          <td colSpan={3}>
                            <div className="task-details">
                              <div className="task-details-header">
                                <div className="task-details-title">
                                  {(payload as any).title || "Untitled"}
                                </div>
                                {(payload as any).area && (
                                  <span className="badge">Area: {(payload as any).area}</span>
                                )}
                              </div>
                              {(payload as any).description && (
                                <p className="task-details-description">
                                  {(payload as any).description}
                                </p>
                              )}
                              <div className="task-details-grid">
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Requirements</div>
                                  {renderTaskList((payload as any).requirement_refs, "None listed")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Design Refs</div>
                                  {renderTaskList((payload as any).design_refs, "None listed")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Dependencies</div>
                                  {renderTaskList((payload as any).depends_on, "None")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Parallelizable</div>
                                  {renderTaskList((payload as any).parallelizable_with, "None")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Estimate</div>
                                  <span className="task-detail-value">
                                    {(payload as any).estimate_days ?? "—"} day(s)
                                  </span>
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Complexity</div>
                                  <span className="task-detail-value">
                                    {(payload as any).complexity ? formatTitle(String((payload as any).complexity)) : "—"}
                                  </span>
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Risk</div>
                                  <span className="task-detail-value">
                                    {(payload as any).risk_level ? formatTitle(String((payload as any).risk_level)) : "—"}
                                  </span>
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Critical Path</div>
                                  <span className="task-detail-value">
                                    {(payload as any).on_critical_path ? "Yes" : "No"}
                                  </span>
                                </div>
                              </div>
                              <div className="task-detail-card">
                                <div className="task-detail-label">Acceptance Criteria</div>
                                {acceptance.length ? (
                                  <ul className="task-criteria">
                                    {acceptance.map((criterion: any, idx: number) => {
                                      const verify = criterion?.verify || {};
                                      const verifyText = [
                                        verify.type ? `(${verify.type})` : "",
                                        verify.value || verify.expect || ""
                                      ]
                                        .filter(Boolean)
                                        .join(" ");
                                      return (
                                        <li key={`${t.id}-criterion-${idx}`}>
                                          <div className="task-criteria-title">
                                            {criterion?.criterion || `Criterion ${idx + 1}`}
                                          </div>
                                          {verifyText && (
                                            <div className="task-criteria-verify">
                                              Verify: {verifyText}
                                            </div>
                                          )}
                                        </li>
                                      );
                                    })}
                                  </ul>
                                ) : (
                                  <span className="muted">No acceptance criteria listed.</span>
                                )}
                              </div>
                              <div className="task-details-grid">
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Tests Required</div>
                                  {renderTaskList((payload as any).tests_required, "None")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Test Names</div>
                                  {renderTaskList((payload as any).test_names, "None")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Deliverables</div>
                                  {renderTaskList((payload as any).deliverables, "None")}
                                </div>
                                <div className="task-detail-card">
                                  <div className="task-detail-label">Risk Notes</div>
                                  <span className="task-detail-value">
                                    {(payload as any).risk_notes || "None"}
                                  </span>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>

        </section>
      )}

      {view === "activity" && (
        <>
          <section className="panel resizable live-feed-panel">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <h2 style={{ margin: 0 }}>Messages</h2>
                  <span className={`live-indicator ${streamConnected ? "on" : "off"}`}>
                    <span className="live-dot" />
                    OpenCode
                  </span>
                  <span className="badge">{messageThreads.length}</span>
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <button className="danger" onClick={clearStream}>
                  <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                    <path
                      fill="currentColor"
                      d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
                    />
                  </svg>
                  Clear OpenCode Events
                </button>
              </div>
            </div>
            <div className="chip-group" style={{ marginTop: 10 }}>
              <span className="chip-label">Running Tasks</span>
              <button
                className={`chip ${messageTaskTab === "all" ? "active" : ""}`}
                type="button"
                onClick={() => setMessageTaskTab("all")}
              >
                All
                <span className="chip-count">{messageTaskCounts.all}</span>
              </button>
              {runningTasks.map((task) => (
                <button
                  key={task.id}
                  className={`chip task-chip ${messageTaskTab === task.id ? "active" : ""}`}
                  type="button"
                  onClick={() => setMessageTaskTab(task.id)}
                  title={`${task.id} — ${task.payload?.title || "Untitled"}`}
                >
                  <span className="task-chip-label">{formatTaskTabLabel(task)}</span>
                  <span className="chip-count">{messageTaskCounts[task.id] ?? 0}</span>
                </button>
              ))}
            </div>
            <div className="message-scroll" ref={messageFeedRef}>
              {messageThreads.length === 0 ? (
                <div className="notice">No messages yet.</div>
              ) : (
                <div className="message-document">
                  {messageThreads.map((thread, idx) => {
                    const isLive = streamConnected && idx === messageThreads.length - 1;
                    if (isLive) {
                      return (
                        <div key={thread.id} className="message-chunk message-live">
                          <div className="message-live-content">
                            <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                              {thread.text}
                            </ReactMarkdown>
                          </div>
                          <span className="typing-cursor" aria-hidden="true" />
                        </div>
                      );
                    }
                    return (
                      <div key={thread.id} className="message-chunk">
                        <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                          {thread.text}
                        </ReactMarkdown>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
              <button
                className={`chip ${followMessages ? "active" : ""}`}
                onClick={() => {
                  setFollowMessages((prev) => {
                    const next = !prev;
                    if (next) {
                      requestAnimationFrame(() => {
                        if (messageFeedRef.current) {
                          messageFeedRef.current.scrollTop = messageFeedRef.current.scrollHeight;
                        }
                      });
                    }
                    return next;
                  });
                }}
                type="button"
              >
                Follow
              </button>
            </div>
          </section>
          <section className="panel" id="system-logs">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <h2>System Logs</h2>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <button
                  className={`chip ${onlyAlerts ? "active" : ""}`}
                  onClick={() => setOnlyAlerts((prev) => !prev)}
                  type="button"
                >
                  Alerts Only
                </button>
                <select
                  className="filter-input"
                  value={logLimit}
                  onChange={(e) => setLogLimit(Number(e.target.value))}
                >
                  {[50, 120, 200].map((count) => (
                    <option key={count} value={count}>
                      Last {count}
                    </option>
                  ))}
                </select>
                <input
                  className="filter-input"
                  placeholder="Filter system logs..."
                  value={logFilter}
                  onChange={(e) => setLogFilter(e.target.value)}
                />
              </div>
            </div>
            <div className="system-log-scroll">
              <div className="system-log-list">
                {filteredLogs.slice(0, logLimit).length === 0 && (
                  <div className="notice">No system logs yet.</div>
                )}
                {filteredLogs.slice(0, logLimit).map((l) => {
                  const level = (l.level || "info").toLowerCase();
                  const levelColor =
                    level.includes("error")
                      ? "#f87171"
                      : level.includes("warn")
                      ? "#fbbf24"
                      : "#38bdf8";
                  return (
                    <div key={l.id} className="system-log-row">
                      <div className="system-log-meta">
                        <div className="system-log-time">{formatTimestamp(l.ts)}</div>
                        <div className="system-log-pills">
                          <span className="badge" style={{ borderColor: levelColor, color: levelColor }}>
                            {formatTitle(l.level || "info")}
                          </span>
                          {l.task_id && <span className="badge">Task {l.task_id}</span>}
                        </div>
                      </div>
                      <div className="system-log-body">{renderSystemLogMessage(l, { showTaskBadge: false })}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>

          <section className="panel agent-logs-panel" id="agent-logs">
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <h2>Agent Logs</h2>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <input
                    className="filter-input"
                    placeholder="Filter agent logs..."
                    value={agentLogFilter}
                    onChange={(e) => setAgentLogFilter(e.target.value)}
                  />
                  <select
                    className="filter-input"
                    value={agentLogLimit}
                    onChange={(e) => setAgentLogLimit(Number(e.target.value))}
                  >
                    {[50, 120, 200].map((count) => (
                      <option key={count} value={count}>
                        Last {count}
                      </option>
                    ))}
                  </select>
                  <button className="danger" onClick={clearLogs} type="button">
                    <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                      <path
                        fill="currentColor"
                        d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
                      />
                    </svg>
                    Clear Logs
                  </button>
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div className="chip-group">
                  <button className="chip" type="button" onClick={() => setAllAgentFilters(true)}>
                    All
                  </button>
                  <button className="chip" type="button" onClick={() => setAllAgentFilters(false)}>
                    None
                  </button>
                </div>
                <div className="chip-group">
                  <span className="chip-label">Type</span>
                  {sortFilterEntries(agentFilterCounts.typeCounts).map(([key, count]) => (
                    <button
                      key={key}
                      className={`chip ${agentTypeFilters[key] ? "active" : ""}`}
                      onClick={() => setAgentTypeFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
                      type="button"
                    >
                      {formatAgentFilterLabel(key, "type")}
                      <span className="chip-count">{count}</span>
                    </button>
                  ))}
                </div>
                <div className="chip-group">
                  <span className="chip-label">Agent</span>
                  {sortFilterEntries(agentFilterCounts.agentCounts).map(([key, count]) => (
                    <button
                      key={key}
                      className={`chip ${agentNameFilters[key] ? "active" : ""}`}
                      onClick={() => setAgentNameFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
                      type="button"
                    >
                      {formatAgentFilterLabel(key, "agent")}
                      <span className="chip-count">{count}</span>
                    </button>
                  ))}
                </div>
                <div className="chip-group">
                  <span className="chip-label">Model</span>
                  {sortFilterEntries(agentFilterCounts.modelCounts).map(([key, count]) => (
                    <button
                      key={key}
                      className={`chip ${agentModelFilters[key] ? "active" : ""}`}
                      onClick={() => setAgentModelFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
                      type="button"
                    >
                      {formatAgentFilterLabel(key, "model")}
                      <span className="chip-count">{count}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <div
              className="agent-logs-scroll"
              ref={agentLogsRef}
              onScroll={() => {
                const node = agentLogsRef.current;
                if (!node) return;
                const atBottom = node.scrollHeight - node.scrollTop - node.clientHeight < 40;
                setFollowAgentLogs(atBottom);
              }}
            >
              <table className="table agent-logs-table">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Task</th>
                    <th>Source</th>
                    <th>Meta</th>
                  </tr>
                </thead>
                <tbody>
                  {orderedAgentLogs.map((l) => {
                    const tokenMeta = getAgentLogTokenSummary(l);
                    return (
                      <Fragment key={l.id}>
                        <tr className="agent-log-meta">
                          <td>{formatTimestamp(l.ts)}</td>
                          <td>{l.task_id || "-"}</td>
                          <td>{l.source || "-"}</td>
                          <td className="agent-log-meta-detail">
                            {tokenMeta ? (
                              <div className="token-pills">
                                {tokenMeta.input !== null && (
                                  <span className="badge token-badge">In {tokenMeta.input}</span>
                                )}
                                {tokenMeta.output !== null && (
                                  <span className="badge token-badge">Out {tokenMeta.output}</span>
                                )}
                              </div>
                            ) : (
                              "Details"
                            )}
                          </td>
                        </tr>
                        <tr className="agent-log-body">
                          <td colSpan={4} className="agent-log-body-cell">
                            <div className="agent-log-body-label">Message</div>
                            <div className="agent-log-body-divider" aria-hidden="true" />
                            {renderAgentLogMessage(l)}
                          </td>
                        </tr>
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
              <button
                className={`chip ${followAgentLogs ? "active" : ""}`}
                onClick={() => {
                  setFollowAgentLogs((prev) => {
                    const next = !prev;
                    if (next && agentLogsRef.current) {
                      agentLogsRef.current.scrollTop = agentLogsRef.current.scrollHeight;
                    }
                    return next;
                  });
                }}
                type="button"
              >
                Follow
              </button>
            </div>
          </section>
          <section className="panel resizable live-feed-panel activity-stream-panel" id="activity-stream">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <h2 style={{ margin: 0 }}>Activity Stream</h2>
                  <span className={`live-indicator ${streamConnected ? "on" : "off"}`}>
                    <span className="live-dot" />
                    OpenCode
                  </span>
                  <span className={`live-indicator ${pollHealthy ? "on" : "off"}`}>
                    <span className="live-dot" />
                    Polling
                  </span>
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div className="chip-group">
                  <button className="chip" type="button" onClick={() => setAllFeedFilters(true)}>
                    All
                  </button>
                  <button className="chip" type="button" onClick={setOpenCodeOnlyFilters}>
                    OpenCode
                  </button>
                  <button className="chip" type="button" onClick={() => setAllFeedFilters(false)}>
                    None
                  </button>
                </div>
                <input
                  className="filter-input"
                  placeholder="Search activity..."
                  value={feedFilter}
                  onChange={(e) => setFeedFilter(e.target.value)}
                />
                <div className="chip-group">
                  {FEED_FILTERS.map((filter) => (
                    <button
                      key={filter.id}
                      className={`chip ${feedFilters[filter.id] ? "active" : ""}`}
                      onClick={() =>
                        setFeedFilters((prev) => ({ ...prev, [filter.id]: !prev[filter.id] }))
                      }
                      type="button"
                    >
                      {filter.label}
                      <span className="chip-count">{feedCounts[filter.id]}</span>
                    </button>
                  ))}
                </div>
                <button className="danger" onClick={clearStream}>
                  <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                    <path
                      fill="currentColor"
                      d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
                    />
                  </svg>
                  Clear OpenCode Events
                </button>
              </div>
            </div>
            <div className="live-feed-scroll" ref={liveFeedRef}>
              {filteredLiveEvents.length === 0 && (
                <div className="notice">No recent activity from selected sources.</div>
              )}
              {filteredLiveEvents.map((event) => {
                const eventLabel =
                  event.kind === "opencode" ? (EVENT_TYPE_LABELS[event.label] || event.label) : event.label;
                return (
                  <div
                    key={event.id}
                    style={{
                      display: "grid",
                      gap: 6,
                      padding: "10px 12px",
                      borderRadius: 14,
                      border: "1px solid var(--line)",
                      background: "rgba(12, 17, 29, 0.7)"
                    }}
                  >
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                      <span className="badge">{event.kind}</span>
                      <span className="badge">{eventLabel}</span>
                      <span style={{ color: "var(--muted)", fontSize: 12 }}>{formatTimestamp(event.ts)}</span>
                      <span style={{ color: "var(--muted)", fontSize: 12 }}>Task: {event.task}</span>
                    </div>
                    <div style={{ fontFamily: "\"IBM Plex Mono\", monospace", fontSize: 12 }}>
                      {formatLiveMessage(event.message)}
                    </div>
                  </div>
                );
              })}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
              <button
                className={`chip ${followFeed ? "active" : ""}`}
                onClick={() => {
                  setFollowFeed((prev) => {
                    const next = !prev;
                    if (next) {
                      requestAnimationFrame(() => {
                        if (liveFeedRef.current) {
                          liveFeedRef.current.scrollTop = liveFeedRef.current.scrollHeight;
                        }
                      });
                    }
                    return next;
                  });
                }}
                type="button"
              >
                Follow
              </button>
            </div>
          </section>
        </>
      )}

    </div>
  );
}
