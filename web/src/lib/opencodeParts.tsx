import React from "react";
import type { OpenCodePartView } from "./types";

export const normalizePartType = (value: string) =>
  value.replace(/[\s.-]+/g, "_").toLowerCase();

export const isStructuredPart = (value: string) => {
  const normalized = normalizePartType(value);
  return (
    normalized === "step_start"
    || normalized === "step_finish"
    || normalized === "reasoning"
    || normalized === "analysis"
  );
};

const parsePartJson = (raw?: string): Record<string, unknown> | null => {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object") {
      return parsed as Record<string, unknown>;
    }
  } catch {
    return null;
  }
  return null;
};

const readStructuredText = (value: unknown): string | null => {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    const parts = value
      .map((item) => readStructuredText(item))
      .filter((item): item is string => Boolean(item));
    return parts.length ? parts.join("") : null;
  }
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    if (typeof obj.text === "string") return obj.text;
    if (typeof obj.content === "string") return obj.content;
    if (typeof obj.value === "string") return obj.value;
    if (typeof obj.delta === "string") return obj.delta;
    if (obj.delta && typeof obj.delta === "object") {
      const deltaObj = obj.delta as Record<string, unknown>;
      if (typeof deltaObj.text === "string") return deltaObj.text;
    }
    if (Array.isArray(obj.content)) {
      return readStructuredText(obj.content);
    }
  }
  return null;
};

export const buildPartRows = (
  part: OpenCodePartView,
  renderValue: (value: unknown) => React.ReactElement
) => {
  const data = parsePartJson(part.raw);
  if (!data) return null;
  const normalized = normalizePartType(part.type || "");
  const rows: Array<{ key: string; value: unknown }> = [];
  const addRow = (key: string, value: unknown) => {
    if (value === undefined || value === null) return;
    if (typeof value === "string" && !value.trim()) return;
    rows.push({ key, value });
  };
  const contentText =
    readStructuredText(data.content)
    ?? readStructuredText(data.text)
    ?? readStructuredText(data.delta)
    ?? readStructuredText(data.message)
    ?? readStructuredText(data);

  if (normalized === "step_start" || normalized === "step_finish") {
    addRow("step", data.step ?? data.name ?? data.title);
    addRow("status", data.status);
    addRow("summary", data.summary ?? data.description);
    addRow("tool", data.tool ?? data.action ?? data.tool_name);
    addRow("inputs", data.inputs ?? data.args ?? data.arguments);
    addRow("output", data.output ?? data.result);
    addRow("duration", data.duration_ms ?? data.duration ?? data.elapsed_ms);
    addRow("index", data.index ?? data.step_index);
    addRow("content", contentText);
  } else if (normalized === "reasoning" || normalized === "analysis") {
    addRow("summary", data.summary ?? data.title);
    addRow("reasoning", data.reasoning ?? data.analysis ?? data.text ?? contentText);
    addRow("action", data.action ?? data.tool);
    addRow("inputs", data.inputs ?? data.args ?? data.arguments);
  }

  if (!rows.length) {
    Object.entries(data).forEach(([key, value]) => {
      addRow(key, value);
    });
  }

  if (!rows.length) return null;
  return (
    <table className="table log-detail-table">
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
