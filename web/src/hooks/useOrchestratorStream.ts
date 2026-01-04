import { useCallback, useEffect, useState } from "react";
import type { Log, Task } from "../lib/types";

export const useOrchestratorStream = () => {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [agentLogs, setAgentLogs] = useState<Log[]>([]);
  const [status, setStatus] = useState("idle");
  const [apiError, setApiError] = useState<string | null>(null);
  const [systemStatus, setSystemStatus] = useState<string>("ok");
  const [systemIssues, setSystemIssues] = useState<Array<Record<string, unknown>>>([]);
  const [systemLogRef, setSystemLogRef] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [lastUpdateAt, setLastUpdateAt] = useState<number | null>(null);

  const fetchJson = useCallback(async (url: string) => {
    const res = await fetch(url);
    let payload: any = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    if (!res.ok) {
      const detail = typeof payload?.detail === "string"
        ? payload.detail
        : payload?.detail?.message || payload?.detail?.error || payload?.error;
      const message = detail || res.statusText || `HTTP ${res.status}`;
      throw new Error(`${url}: ${message}`);
    }
    return payload;
  }, []);

  const loadInitialState = useCallback(async () => {
    try {
      const [tasksData, logsData, agentLogsData, statusData] = await Promise.all([
        fetchJson("/api/tasks"),
        fetchJson("/api/logs"),
        fetchJson("/api/agent-logs?limit=200"),
        fetchJson("/api/status")
      ]);

      setTasks(tasksData as Task[]);
      setLogs(logsData as Log[]);
      setAgentLogs(agentLogsData as Log[]);
      if (statusData?.status) setStatus(statusData.status);
      if (statusData?.system_status) setSystemStatus(statusData.system_status);
      if (Array.isArray(statusData?.system_issues)) setSystemIssues(statusData.system_issues);
      if (statusData?.system_log_ref) setSystemLogRef(statusData.system_log_ref);
      setApiError(null);
    } catch (e) {
      console.error("Failed to load initial state", e);
      setApiError(e instanceof Error ? e.message : String(e));
    }
  }, [fetchJson]);

  useEffect(() => {
    loadInitialState();

    let source: EventSource | null = null;
    let retryTimer: number | null = null;
    let closed = false;

    const connect = () => {
        if (closed) return;
        source = new EventSource("/api/stream");
        
        source.onopen = () => {
            loadInitialState().then(() => setConnected(true));
        };

        source.addEventListener("task_updated", (e) => {
            try {
                const task = JSON.parse((e as MessageEvent).data) as Task;
                setTasks(prev => {
                    const idx = prev.findIndex(t => t.id === task.id);
                    if (idx >= 0) {
                        const next = [...prev];
                        next[idx] = task;
                        return next;
                    }
                    return [...prev, task];
                });
                setLastUpdateAt(Date.now());
            } catch (err) {
                console.error("Error parsing task_updated", err);
            }
        });

        source.addEventListener("log_added", (e) => {
            try {
                const log = JSON.parse((e as MessageEvent).data) as Log;
                setLogs(prev => [log, ...prev].slice(0, 1000)); // Keep last 1000
                setLastUpdateAt(Date.now());
                
                // Also parse system logs for scheduler state changes if needed
                // But we probably rely on explicit status updates or just infer from tasks
                // Actually, scheduler status (paused/running) is not emitted as an event yet from Store
                // wait, Store doesn't know about scheduler state.
                // We might need to poll status or emit status events from Scheduler?
                // For now, let's keep polling status periodically or rely on logs.
            } catch (err) {
                console.error("Error parsing log_added", err);
            }
        });

        source.addEventListener("agent_log_added", (e) => {
             try {
                const log = JSON.parse((e as MessageEvent).data) as Log;
                setAgentLogs(prev => [log, ...prev].slice(0, 2000)); // Keep last 2000
                setLastUpdateAt(Date.now());
            } catch (err) {
                console.error("Error parsing agent_log_added", err);
            }
        });
        
        source.addEventListener("reset", () => {
            setTasks([]);
            setLogs([]);
            setAgentLogs([]);
            setLastUpdateAt(Date.now());
        });
        
        source.addEventListener("logs_cleared", () => {
            setLogs([]);
            setAgentLogs([]);
            setLastUpdateAt(Date.now());
        });

        source.onerror = () => {
            setConnected(false);
            if (source) {
                source.close();
                source = null;
            }
            if (!closed) {
                retryTimer = window.setTimeout(connect, 3000);
            }
        };
    };

    connect();

    return () => {
        closed = true;
        if (source) source.close();
        if (retryTimer) clearTimeout(retryTimer);
    };
  }, [loadInitialState]);

  // Periodic status check (lighter than full polling) to keep scheduler state in sync
  useEffect(() => {
    const id = setInterval(async () => {
        try {
            const s = await fetchJson("/api/status");
            if (s.status) setStatus(s.status);
            if (s.system_status) setSystemStatus(s.system_status);
            if (Array.isArray(s.system_issues)) setSystemIssues(s.system_issues);
            if (s.system_log_ref) setSystemLogRef(s.system_log_ref);
            setApiError(null);
        } catch (e) {
            setApiError(e instanceof Error ? e.message : String(e));
        }
    }, 5000);
    return () => clearInterval(id);
  }, [fetchJson]);

  return {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    apiError,
    systemStatus,
    systemIssues,
    systemLogRef,
    connected,
    lastUpdateAt,
    reload: loadInitialState
  };
};
