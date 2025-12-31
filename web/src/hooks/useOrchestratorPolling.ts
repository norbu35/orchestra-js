import { useCallback, useEffect, useState } from "react";

import type { Log, Task } from "../lib/types";

type PollCallbacks = {
  pollMs: number;
  onPollError: (err: unknown) => void;
  onPollSuccess?: () => void;
};

export const useOrchestratorPolling = ({ pollMs, onPollError, onPollSuccess }: PollCallbacks) => {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [agentLogs, setAgentLogs] = useState<Log[]>([]);
  const [status, setStatus] = useState("idle");
  const [pollConnected, setPollConnected] = useState(false);
  const [lastPollAt, setLastPollAt] = useState<number | null>(null);

  const loadTasks = useCallback(async () => {
    const res = await fetch("/api/tasks");
    if (!res.ok) throw new Error(`Failed to fetch tasks: ${res.status}`);
    const data = (await res.json()) as Task[];
    setTasks(Array.isArray(data) ? data : []);
  }, []);

  const loadLogs = useCallback(async () => {
    const res = await fetch("/api/logs");
    if (!res.ok) throw new Error(`Failed to fetch logs: ${res.status}`);
    const data = (await res.json()) as Log[];
    setLogs(Array.isArray(data) ? data : []);
  }, []);

  const loadAgentLogs = useCallback(async () => {
    const res = await fetch("/api/agent-logs?limit=200");
    if (!res.ok) throw new Error(`Failed to fetch agent logs: ${res.status}`);
    const data = (await res.json()) as Log[];
    setAgentLogs(Array.isArray(data) ? data : []);
  }, []);

  const loadStatus = useCallback(async () => {
    const res = await fetch("/api/status");
    if (res.status === 404) {
      return;
    }
    if (!res.ok) throw new Error(`Failed to fetch status: ${res.status}`);
    const payload = (await res.json()) as { status?: string };
    if (payload?.status) {
      setStatus(payload.status);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const tick = async () => {
      try {
        await Promise.all([loadTasks(), loadLogs(), loadAgentLogs(), loadStatus()]);
        if (!active) return;
        setLastPollAt(Date.now());
        setPollConnected(true);
        onPollSuccess?.();
      } catch (err) {
        if (!active) return;
        setPollConnected(false);
        onPollError(err);
      }
    };
    tick();
    const id = setInterval(tick, pollMs);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [loadTasks, loadLogs, loadAgentLogs, loadStatus, onPollError, onPollSuccess, pollMs]);

  return {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    pollConnected,
    lastPollAt,
    loadTasks,
    loadLogs,
    loadAgentLogs,
    loadStatus
  };
};
