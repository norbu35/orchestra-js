import type { FeedFilterId } from "./constants";

export type Task = {
  id: string;
  status: string;
  payload: { title?: string };
  depends_on?: string[];
  current_phase?: string | null;
  current_phase_status?: string | null;
  blocked_reason?: string | null;
  retry_at?: string | null;
};

export type Log = {
  id: number | string;
  ts: string;
  task_id?: string | null;
  level?: string;
  source?: string;
  message: string;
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
  renderValue: (value: unknown) => JSX.Element;
};

export type AgentLogFilterMeta = {
  source: string;
  agent: string;
  model: string;
};
