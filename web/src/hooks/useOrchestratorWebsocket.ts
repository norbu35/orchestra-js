import { useCallback, useEffect, useState, useRef } from "react";
import type { Log, Task } from "../lib/types";

type WebSocketMessage = {
  type: string;
  data: any;
};

export const useOrchestratorWebsocket = () => {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [logs, setLogs] = useState<Log[]>([]);
  const [agentLogs, setAgentLogs] = useState<Log[]>([]);
  const [status, setStatus] = useState("idle");
  const [connected, setConnected] = useState(false);
  const [lastUpdateAt, setLastUpdateAt] = useState<number | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<number | null>(null);
  const isMountedRef = useRef(true);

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

  const disconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    if (wsRef.current) {
      try {
        wsRef.current.close(1000, "client disconnect");
      } catch {
        wsRef.current.close();
      }
      wsRef.current = null;
    }
    setConnected(false);
  }, []);

  const connect = useCallback(() => {
    // Clean up any existing connection
    disconnect();

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/api/ws`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log("WebSocket connected");
      setConnected(true);
      setLastUpdateAt(Date.now());
      // Load initial state after connection
      loadInitialState().then(() => {
        console.log("Initial state loaded");
      });
    };

    ws.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data) as WebSocketMessage;
        handleMessage(message);
        setLastUpdateAt(Date.now());
      } catch (err) {
        console.error("Error parsing WebSocket message", err);
      }
    };

    ws.onerror = (error) => {
      console.error("WebSocket error", error);
      setConnected(false);
    };

    ws.onclose = (event) => {
      console.log("WebSocket closed", event.code, event.reason);
      setConnected(false);

      // Attempt to reconnect if not intentionally closed
      if (event.code !== 1000 && isMountedRef.current) { // 1000 = normal closure
        const delay = 3000; // Start with 3 seconds
        console.log(`Attempting to reconnect in ${delay}ms...`);
        reconnectTimeoutRef.current = window.setTimeout(() => {
          if (!isMountedRef.current) return;
          connect();
        }, delay);
      }
    };
  }, [disconnect, loadInitialState]);

  const handleMessage = useCallback((message: WebSocketMessage) => {
    switch (message.type) {
      case "task_updated": {
        const task = message.data as Task;
        setTasks(prev => {
          const idx = prev.findIndex(t => t.id === task.id);
          if (idx >= 0) {
            const next = [...prev];
            next[idx] = task;
            return next;
          }
          return [...prev, task];
        });
        break;
      }

      case "log_added": {
        const log = message.data as Log;
        setLogs(prev => [log, ...prev].slice(0, 1000)); // Keep last 1000
        break;
      }

      case "agent_log_added": {
        const log = message.data as Log;
        setAgentLogs(prev => [log, ...prev].slice(0, 2000)); // Keep last 2000
        break;
      }

      case "reset": {
        setTasks([]);
        setLogs([]);
        setAgentLogs([]);
        break;
      }

      case "logs_cleared": {
        setLogs([]);
        setAgentLogs([]);
        break;
      }

      case "connected": {
        // Initial connection message, data may have initial state
        console.log("WebSocket connected:", message.data);
        break;
      }

      case "heartbeat":
      case "ping": {
        // Keep alive messages, ignore
        break;
      }

      default: {
        console.log("Unknown message type:", message.type, message.data);
      }
    }
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    connect();

    return () => {
      isMountedRef.current = false;
      disconnect();
    };
  }, [connect, disconnect]);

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

  const reload = useCallback(() => {
    loadInitialState();
  }, [loadInitialState]);

  return {
    tasks,
    logs,
    agentLogs,
    status,
    setStatus,
    connected,
    lastUpdateAt,
    reload,
  };
};
