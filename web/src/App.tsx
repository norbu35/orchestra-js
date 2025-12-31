import { useEffect, useMemo, useRef, useState } from "react";

const POLL_MS = 2000;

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
  if (type === "message.part.updated") return "message.part.updated";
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
  const [onlyAlerts, setOnlyAlerts] = useState(false);
  const [logLimit, setLogLimit] = useState(120);
  const [agentLogLimit, setAgentLogLimit] = useState(120);
  const [followFeed, setFollowFeed] = useState(true);
  const liveFeedRef = useRef<HTMLDivElement | null>(null);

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
      setStatus("idle");
      setError(err instanceof Error ? err.message : String(err));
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

  const clearStream = () => {
    setOpencodeEvents([]);
  };

  useEffect(() => {
    let active = true;
    const tick = async () => {
      try {
        await Promise.all([loadTasks(), loadLogs(), loadAgentLogs()]);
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

      setOpencodeEvents((prev) => {
        const next = [
          {
            id: makeEventId(),
            ts: new Date().toISOString(),
            type: normalized.type,
            directory: normalized.directory,
            properties: normalized.properties,
            raw: normalized.raw
          },
          ...prev
        ];
        return next.slice(0, 200);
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
      ...opencodeEvents.map((event) => ({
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
              <td style={{ width: 160, color: "var(--muted)" }}>{row.key}</td>
              <td>{renderValue(row.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  };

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

  const filteredAgentLogs = useMemo(() => {
    const needle = agentLogFilter.trim().toLowerCase();
    const base = onlyAlerts
      ? agentLogs.filter((l) =>
          ["warn", "error"].some((level) => (l.source || "").toLowerCase().includes(level))
        )
      : agentLogs;
    if (!needle) return base;
    return base.filter((l) =>
      `${l.ts} ${l.task_id ?? ""} ${l.source ?? ""} ${l.message}`.toLowerCase().includes(needle)
    );
  }, [agentLogs, agentLogFilter, onlyAlerts]);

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

  return (
    <div className="app">
      <header className="header">
        <div className="title">
          <span>Orchestra Control</span>
          <h1>Agent Orchestration Console</h1>
        </div>
        <div className="status-pill">
          <span className="dot" />
          Status: {status}
        </div>
      </header>

      <section className="cards">
        {[
          { label: "Total", value: stats.total },
          { label: "Pending", value: stats.pending },
          { label: "Running", value: stats.running },
          { label: "Done", value: stats.done },
          { label: "Retry", value: stats.retry },
          { label: "Stopped", value: stats.stopped }
        ].map((item) => (
          <div className="card" key={item.label}>
            <span>{item.label}</span>
            <h3>{item.value}</h3>
          </div>
        ))}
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
                {tasks.map((t) => (
                  <tr key={t.id}>
                    <td>{t.id} — {t.payload?.title || "Untitled"}</td>
                    <td className="task-status-cell">
                      <div style={{ display: "grid", gap: 4 }}>
                        <span className={`badge status-pill ${statusClass(t.status || "pending")}`}>
                          {formatStatusLabel(t.status || "unknown")}
                        </span>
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
                ))}
              </tbody>
            </table>
          </div>

        </section>
      )}

      {view === "activity" && (
        <>
          <section className="panel" id="agent-logs">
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
            <table className="table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Task</th>
                  <th>Level</th>
                  <th>Message</th>
                </tr>
              </thead>
              <tbody>
                {filteredLogs.slice(0, logLimit).map((l) => (
                  <tr key={l.id}>
                    <td>{formatTimestamp(l.ts)}</td>
                    <td>{l.task_id || "-"}</td>
                    <td>{l.level || "-"}</td>
                    <td>{l.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="panel">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
              <h2>Agent Logs</h2>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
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
            <table className="table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Task</th>
                  <th>Source</th>
                  <th>Message</th>
                </tr>
              </thead>
              <tbody>
                {filteredAgentLogs.slice(0, agentLogLimit).map((l) => (
                  <tr key={l.id}>
                    <td>{formatTimestamp(l.ts)}</td>
                    <td>{l.task_id || "-"}</td>
                    <td>{l.source || "-"}</td>
                    <td><pre className="log-box">{l.message}</pre></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="panel resizable live-feed-panel">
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
