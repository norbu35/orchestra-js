export const formatTitle = (value: string) =>
  value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (match) => match.toUpperCase());

export const formatLogEvent = (value: string) =>
  formatTitle(value.replace(/[.]+/g, " "));

export const formatAgentFilterLabel = (value: string, kind: "type" | "agent" | "model") => {
  if (value === "Unknown") return "Unknown";
  if (kind === "model") return value;
  if (value.toLowerCase() === "opencode") return "OpenCode";
  return formatTitle(value);
};

export const sortFilterEntries = (counts: Record<string, number>) =>
  Object.entries(counts).sort((a, b) => a[0].localeCompare(b[0]));

export const parseTimestamp = (ts: string) => {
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

export const formatTimestamp = (ts: string) => {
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

export const formatStatusLabel = (value: string) =>
  value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (match) => match.toUpperCase());

export const statusClass = (value: string) => {
  const normalized = value.toLowerCase();
  if (normalized === "in_progress" || normalized === "running") return "status-running";
  if (normalized === "done" || normalized === "complete" || normalized === "completed") return "status-done";
  if (normalized === "blocked") return "status-blocked";
  if (normalized === "pending" || normalized === "retry_scheduled") return "status-pending";
  if (normalized === "stopped") return "status-blocked";
  return "status-pending";
};

export const formatDuration = (ms: number) => {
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
