import { useCallback, useEffect, useState } from "react";
import type { Log, Task } from "../lib/types";

export const useOrchestratorStream = () => {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [agentLogs, setAgentLogs] = useState<Log[]>([]);
  const [status, setStatus] = useState("idle");
  const [connected, setConnected] = useState(false);
  const [lastUpdateAt, setLastUpdateAt] = useState<number | null>(null);

  const loadInitialState = useCallback(async () => {
    try {
      const [tasksRes, logsRes, agentLogsRes, statusRes] = await Promise.all([
        fetch("/api/tasks"),
        fetch("/api/logs"),
        fetch("/api/agent-logs?limit=200"),
        fetch("/api/status")
      ]);

      if (tasksRes.ok) setTasks((await tasksRes.json()) as Task[]);
      if (logsRes.ok) setLogs((await logsRes.json()) as Log[]);
      if (agentLogsRes.ok) setAgentLogs((await agentLogsRes.json()) as Log[]);
      if (statusRes.ok) {
         const s = await statusRes.json();
         if (s.status) setStatus(s.status);
      }
    } catch (e) {
      console.error("Failed to load initial state", e);
    }
  }, []);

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
            const res = await fetch("/api/status");
            if (res.ok) {
                const s = await res.json();
                if (s.status) setStatus(s.status);
            }
        } catch {}
    }, 5000);
    return () => clearInterval(id);
  }, []);

  return {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    connected,
    lastUpdateAt,
    reload: loadInitialState
  };
};
