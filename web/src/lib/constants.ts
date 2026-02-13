import type { AlertRule } from "./types";

export const POLL_MS = 2000;
export const OPENCODE_EVENT_LIMIT = 1500;
export const INCIDENT_RETENTION_HOURS = 24;
export const MAX_SEARCH_RESULTS = 200;

export const FEED_FILTERS = [
  { id: "system", label: "System" },
  { id: "agent", label: "Agent" },
  { id: "session.updated", label: "Session" },
  { id: "permission", label: "Permission" },
  { id: "message.part.updated", label: "Message" },
  { id: "tool.execute", label: "Tool Exec" },
  { id: "tool.result", label: "Tool Result" },
  { id: "file.edited", label: "File Edited" },
  { id: "serverReady", label: "Server Ready" },
  { id: "progressUpdate", label: "Progress" },
  { id: "other", label: "Other" }
] as const;

export type FeedFilterId = typeof FEED_FILTERS[number]["id"];

export const DEFAULT_FEED_FILTERS: Record<FeedFilterId, boolean> = FEED_FILTERS.reduce(
  (acc, filter) => {
    acc[filter.id] = !["system", "agent"].includes(filter.id);
    return acc;
  },
  {} as Record<FeedFilterId, boolean>
);

export const FOLLOW_EVENT_LIMIT = 10;
export const PHASE_ORDER = ["implement", "review", "patch", "qa", "docs", "integrate"] as const;
export const PHASE_AGENT_LABELS: Record<string, string> = {
  implement: "Artisan",
  review: "Inquisitor",
  patch: "Surgeon",
  qa: "Saboteur",
  docs: "Scribe",
  integrate: "Mediator",
  mediate: "Mediator"
};

export const EVENT_TYPE_LABELS: Record<string, string> = {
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
  "response.output_text.delta": "Response Delta",
  "response.output_text.done": "Response Done",
  "session.status": "Session Status",
  "session.idle": "Session Idle",
  "session.compacted": "Session Compacted",
  "tool.execute.before": "Tool Exec",
  "tool.execute.after": "Tool Result",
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

export const TASK_ID_PATTERN = /\bT\d+\b/;
