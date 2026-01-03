import type { FeedFilterId } from "./constants";
import { TASK_ID_PATTERN } from "./constants";

export const categorizeOpencodeType = (type: string): FeedFilterId => {
  if (type.startsWith("permission.")) return "permission";
  if (type.startsWith("session.")) return "session.updated";
  if (type.startsWith("tool.execute.")) {
    if (type.endsWith(".before")) return "tool.execute";
    if (type.endsWith(".after")) return "tool.result";
  }
  if (type.startsWith("response.")) return "message.part.updated";
  if (type === "message.part.updated" || type === "message.updated") return "message.part.updated";
  if (type === "tool.execute") return "tool.execute";
  if (type === "tool.result") return "tool.result";
  if (type === "file.edited") return "file.edited";
  if (type === "serverReady") return "serverReady";
  if (type === "todo.updated") return "progressUpdate";
  if (type === "tui.toast.show") return "progressUpdate";
  if (type === "progressUpdate") return "progressUpdate";
  return "other";
};

export const extractTaskIdFromText = (value: string): string | null => {
  const match = value.match(TASK_ID_PATTERN);
  return match ? match[0] : null;
};

export const readTaskId = (value: unknown, depth = 0): string | null => {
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

export const readStrictTaskId = (value: unknown, depth = 0): string | null => {
  if (depth > 4) return null;
  if (!value || typeof value !== "object") return null;
  const obj = value as Record<string, unknown>;

  for (const key of ["task_id", "taskId", "taskID", "task"]) {
    const val = obj[key];
    if (typeof val === "string") {
      const match = extractTaskIdFromText(val);
      if (match) return match;
    }
  }

  // Recurse into specific structural properties only
  if (obj.payload) {
    const found = readStrictTaskId(obj.payload, depth + 1);
    if (found) return found;
  }
  if (obj.properties) {
    const found = readStrictTaskId(obj.properties, depth + 1);
    if (found) return found;
  }
  if (obj.data) {
    const found = readStrictTaskId(obj.data, depth + 1);
    if (found) return found;
  }

  return null;
};

export const readSessionId = (value: unknown, depth = 0): string | null => {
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
