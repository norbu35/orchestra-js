import React from "react";
import type { FeedFilterId } from "./constants";

export type Task = {
  id: string;
  status: string;
  payload: { title?: string };
  depends_on?: string[];
  current_phase?: string | null;
  current_phase_status?: string | null;
  blocked_reason?: string | null;
  blocked_phase?: string | null;
  retry_at?: string | null;
  updated_at?: string;
  ts?: string;
};

export type Log = {
  id: number | string;
  ts: string;
  task_id?: string | null;
  level?: string;
  source?: string;
  message: string;
  phase?: string | null;
  agent_name?: string | null;
  model_provider?: string | null;
  model_id?: string | null;
  prompt_summary?: string | null;
  opencode_session_id?: string | null;
  correlation_id?: string | null;
  error_type?: string | null;
  error_category?: string | null;
  retryable?: boolean | null;
  tokens_in?: number | null;
  tokens_out?: number | null;
  duration_ms?: number | null;
  attempt?: number | null;
  is_timeout?: boolean | null;
};

export type OpencodeEvent = {
  id: string;
  ts: string;
  seq: number;
  type: string;
  directory?: string | null;
  properties?: Record<string, unknown> | null;
  raw: string;
};

export type LiveEvent = {
  id: string;
  ts: string;
  task: string;
  kind: "system" | "agent" | "opencode";
  category: FeedFilterId;
  label: string;
  message: string;
};

export type OpenCodePartView = {
  id: string;
  type: string;
  role?: string | null;
  text?: string;
  raw?: string;
};

export type OpenCodeLogViewProps = {
  prompt?: string;
  latestText?: string;
  parts: OpenCodePartView[];
  timedOut?: boolean;
  error?: string;
  renderValue: (value: unknown) => React.ReactElement;
};

export type AgentLogFilterMeta = {
  source: string;
  agent: string;
  model: string;
};

export type Incident = {
  id: string;
  ts: string;
  type: "error" | "timeout" | "blocked" | "repair" | "critical";
  severity: "low" | "medium" | "high" | "critical";
  taskId: string | null;
  source: "system" | "agent" | "opencode";
  message: string;
  details: Record<string, unknown>;
  relatedEventIds: string[];
  acknowledged: boolean;
};

export type AlertRule = {
  id: string;
  enabled: boolean;
  name: string;
  condition: "error_count" | "error_rate" | "blocked_time" | "retry_count" | "token_usage";
  threshold: number;
  timeWindow?: number;
  actions: Array<"notification" | "sound" | "highlight">;
};

export type TaskTimelineEvent = {
  id: string;
  ts: string;
  taskId: string;
  phase: string;
  type: "phase_start" | "phase_end" | "error" | "warning" | "agent_call" | "tool_exec";
  agent?: string;
  message?: string;
  duration?: number;
  source?: "system" | "agent" | "opencode";
  event?: string;
  logRef?: string;
};

export type GlobalSearchResult = {
  id: string;
  ts: string;
  source: "system" | "agent" | "opencode";
  taskId: string | null;
  type: string;
  message: string;
};
 
export const DEFAULT_ALERT_RULES: AlertRule[] = [
  {
    id: "error-count",
    enabled: true,
    name: "Multiple Errors (30s)",
    condition: "error_count",
    threshold: 5,
    timeWindow: 30000,
    actions: ["notification", "highlight"]
  },
  {
    id: "blocked-time",
    enabled: true,
    name: "Task Blocked > 5m",
    condition: "blocked_time",
    threshold: 300000,
    actions: ["notification", "highlight"]
  },
  {
    id: "retry-count",
    enabled: true,
    name: "High Retry Count",
    condition: "retry_count",
    threshold: 3,
    actions: ["notification"]
  },
  {
    id: "token-usage",
    enabled: false,
    name: "High Token Usage (1M)",
    condition: "token_usage",
    threshold: 1000000,
    actions: ["notification"]
  }
];
