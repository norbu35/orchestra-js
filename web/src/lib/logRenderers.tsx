import React from "react";
import { EVENT_TYPE_LABELS } from "./constants";
import { formatLogEvent, formatStatusLabel, formatTitle } from "./format";
import { tryParseJson } from "./jsonUtils";
import { isStructuredPart } from "./opencodeParts";
import type { Log, OpenCodePartView } from "./types";
import { OpenCodeLogTabs } from "../components/OpenCodeLogTabs";

export const renderValue = (value: unknown) => {
  if (value === null || value === undefined) {
    return <span className="square-tag">None</span>;
  }
  if (typeof value === "boolean") {
    return (
      <span
        className="square-tag"
        style={{
          borderColor: value ? "#34d399" : "#f87171",
          color: value ? "#86efac" : "#fecaca"
        }}
      >
        {value ? "True" : "False"}
      </span>
    );
  }
  if (typeof value === "number") {
    return (
      <span className="square-tag" style={{ borderColor: "#60a5fa", color: "#bfdbfe" }}>
        {value}
      </span>
    );
  }
  if (typeof value === "string") {
    return (
      <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#e2e8f0" }}>
        {value.replace(/\\n/g, "\n")}
      </pre>
    );
  }
  if (Array.isArray(value)) {
    return (
      <div style={{ display: "grid", gap: 6 }}>
        <span
          className="square-tag"
          style={{ borderColor: "#c084fc", color: "#e9d5ff" }}
        >
          Array · {value.length}
        </span>
        <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#e9d5ff" }}>
          {JSON.stringify(value.slice(0, 5), null, 2)}
          {value.length > 5 ? "\n…" : ""}
        </pre>
      </div>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    return (
      <div style={{ display: "grid", gap: 6 }}>
        <span
          className="square-tag"
          style={{ borderColor: "#38bdf8", color: "#bae6fd" }}
        >
          Object · {entries.length} keys
        </span>
        <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#bae6fd" }}>
          {JSON.stringify(value, null, 2)}
        </pre>
      </div>
    );
  }
  return <span className="square-tag">Unknown</span>;
};

export const renderSystemLogMessage = (log: Log, options?: { showTaskBadge?: boolean }): React.ReactElement => {
  const showTaskBadge = options?.showTaskBadge !== false;
  const parsedResult = tryParseJson(log.message);
  if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
    return <pre className="log-box">{log.message}</pre>;
  }
  const data = parsedResult.value as Record<string, unknown>;
  const event = typeof data.event === "string" ? data.event : null;
  const phase = typeof data.phase === "string" ? data.phase : null;
  const step = typeof data.step === "string" ? data.step : null;
  const task = typeof data.task_id === "string" ? data.task_id : log.task_id ?? null;
  const message = typeof data.message === "string" ? data.message : null;
  const entries = Object.entries(data).filter(
    ([key]) =>
      ![
        "event",
        "phase",
        "step",
        "task_id",
        "message"
      ].includes(key)
  );
  const renderSystemValue = (key: string, value: unknown) => {
    if (key === "status" && typeof value === "string") {
      const label = formatStatusLabel(value);
      const lower = value.toLowerCase();
      const isQa = (phase || "").toLowerCase() === "qa";
      if (isQa && (lower === "pass" || lower === "fail")) {
        return (
          <span className={`status-value ${lower === "pass" ? "qa-pass" : "qa-fail"}`}>
            {label}
          </span>
        );
      }
      return <span className="status-value">{label}</span>;
    }
    return renderValue(value);
  };

  return (
    <div className="log-entry">
      {(event || phase || step || (task && showTaskBadge)) && (
        <div className="system-log-heading">
          <div className="system-log-title">{event ? formatLogEvent(event) : "System Event"}</div>
          <div className="system-log-subtitle">
            {phase && <span>{formatTitle(phase)}</span>}
            {!phase && step && <span>{formatTitle(step)}</span>}
            {task && showTaskBadge && <span>Task {task}</span>}
          </div>
        </div>
      )}
      {message && <div className="log-message">{message}</div>}
      {entries.length > 0 && (
        <table className="table log-detail-table">
          <tbody>
            {entries.map(([key, value]) => (
              <tr key={key}>
                <td className="log-detail-key">{key}</td>
                <td>{renderSystemValue(key, value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
};

export const renderCommandLogMessage = (log: Log): React.ReactElement => {
  const parsedResult = tryParseJson(log.message);
  if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
    return <pre className="log-box">{log.message}</pre>;
  }
  const data = parsedResult.value as Record<string, unknown>;
  const tool = typeof data.tool === "string" ? data.tool : "";
  const command = typeof data.command === "string" ? data.command : "";
  const cwd = typeof data.cwd === "string" ? data.cwd : "";
  const contextEvent = typeof data.context_event === "string" ? data.context_event : "";
  const contextReason = typeof data.context_reason === "string" ? data.context_reason : "";
  const stdout = typeof data.stdout === "string" ? data.stdout : "";
  const stderr = typeof data.stderr === "string" ? data.stderr : "";
  const exitCodeValue = data.exit_code;
  const exitCode =
    typeof exitCodeValue === "number"
      ? exitCodeValue
      : typeof exitCodeValue === "string" && exitCodeValue.trim()
        ? Number(exitCodeValue)
        : null;
  const conflicts = Array.isArray(data.conflicts)
    ? (data.conflicts as unknown[]).filter((item) => typeof item === "string")
    : [];

  const metaEntries: Array<[string, unknown]> = [];
  if (tool) metaEntries.push(["tool", tool]);
  if (cwd) metaEntries.push(["cwd", cwd]);
  if (contextEvent) metaEntries.push(["context_event", contextEvent]);
  if (contextReason) metaEntries.push(["context_reason", contextReason]);
  if (conflicts.length) metaEntries.push(["conflicts", conflicts]);
  if (exitCode !== null) metaEntries.push(["exit_code", Number.isNaN(exitCode) ? exitCodeValue : exitCode]);

  return (
    <div className="log-entry">
      <div className="system-log-heading">
        <div className="system-log-title">{tool ? formatTitle(tool) + " Command" : "Command Output"}</div>
        {contextEvent && (
          <div className="system-log-subtitle">
            <span>{formatLogEvent(contextEvent)}</span>
          </div>
        )}
      </div>
      {contextReason && <div className="log-message">{contextReason}</div>}
      {command && (
        <div className="log-section">
          <div className="log-section-title">Command</div>
          <pre className="log-box">{command}</pre>
        </div>
      )}
      {metaEntries.length > 0 && (
        <table className="table log-detail-table">
          <tbody>
            {metaEntries.map(([key, value]) => (
              <tr key={key}>
                <td className="log-detail-key">{key}</td>
                <td>{renderValue(value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {stdout && (
        <div className="log-section">
          <div className="log-section-title">Stdout</div>
          <pre className="log-box">{stdout}</pre>
        </div>
      )}
      {stderr && (
        <div className="log-section">
          <div className="log-section-title">Stderr</div>
          <pre className="log-box">{stderr}</pre>
        </div>
      )}
    </div>
  );
};

export const renderAgentLogMessage = (log: Log): React.ReactElement => {
  const parsedResult = tryParseJson(log.message);
  if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
    return <pre className="log-box">{log.message}</pre>;
  }
  const data = parsedResult.value as Record<string, unknown>;
  const isOpencode =
    typeof data.status === "string"
    || typeof data.agent === "string"
    || typeof data.prompt === "string"
    || typeof data.latest_message === "object"
    || typeof data.response === "object";

  if (!isOpencode) {
    const entries = Object.entries(data);
    return (
      <table className="table log-detail-table">
        <tbody>
          {entries.map(([key, value]) => (
            <tr key={key}>
              <td className="log-detail-key">{key}</td>
              <td>{renderValue(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }

  const response = (data.response && typeof data.response === "object")
    ? (data.response as Record<string, unknown>)
    : null;
  const latestMessage = (data.latest_message && typeof data.latest_message === "object")
    ? (data.latest_message as Record<string, unknown>)
    : null;
  const prompt = typeof data.prompt === "string" ? data.prompt : "";
  const readPartText = (value: unknown): string | null => {
    if (typeof value === "string") return value;
    if (Array.isArray(value)) {
      const parts = value.map(readPartText).filter(Boolean) as string[];
      return parts.length ? parts.join("") : null;
    }
    if (value && typeof value === "object") {
      const obj = value as Record<string, unknown>;
      const partType = typeof obj.type === "string" ? obj.type : "";
      if (partType && !partType.includes("text")) return null;
      if (typeof obj.text === "string") return obj.text;
      if (typeof obj.content === "string") return obj.content;
      if (typeof obj.value === "string") return obj.value;
      if (typeof obj.delta === "string") return obj.delta;
      if (obj.delta && typeof obj.delta === "object") {
        const deltaObj = obj.delta as Record<string, unknown>;
        if (typeof deltaObj.text === "string") return deltaObj.text;
      }
      if (Array.isArray(obj.content)) {
        return readPartText(obj.content);
      }
    }
    return null;
  };
  const partsRaw = Array.isArray(response?.parts) ? (response?.parts as Array<Record<string, unknown>>) : [];
  const parts: OpenCodePartView[] = partsRaw.map((part, index) => {
    const id = typeof part.id === "string" ? part.id : `part-${index}`;
    const type = typeof part.type === "string" ? part.type : "part";
    const role =
      typeof part.role === "string"
        ? part.role
        : (response?.info && typeof response.info === "object"
          ? (response.info as Record<string, unknown>).role as string | undefined
          : undefined);
    const text = readPartText(part) ?? undefined;
    const raw = text && !isStructuredPart(type) ? undefined : JSON.stringify(part, null, 2);
    return { id, type, role: role ?? null, text, raw };
  });
  const latestText =
    typeof latestMessage?.text === "string"
      ? latestMessage.text
      : "";
  const timedOut = Boolean(data.timed_out);
  const error = typeof data.error === "string" ? data.error : "";

  return (
    <OpenCodeLogTabs
      prompt={prompt || undefined}
      latestText={latestText || undefined}
      parts={parts}
      timedOut={timedOut}
      error={error || undefined}
      renderValue={renderValue}
    />
  );
};

export const formatLiveMessage = (raw: string): React.ReactElement => {
  const parsedResult = tryParseJson(raw);
  if (!parsedResult) {
    const text = raw.replace(/\\n/g, "\n");
    return (
      <pre style={{ margin: 0, whiteSpace: "pre-wrap" }}>
        {text}
      </pre>
    );
  }

  const parsed = parsedResult.value;
  const prefix = parsedResult.prefix;
  const suffix = parsedResult.suffix;

  if (parsed && typeof parsed === "object") {
    const type = (parsed as { type?: string; payload?: { type?: string } }).type
      ?? (parsed as { payload?: { type?: string } }).payload?.type;
    if (type) {
      const label = EVENT_TYPE_LABELS[type] || type;
      const propsValue = (parsed as { properties?: unknown }).properties
        ?? (parsed as { payload?: { properties?: unknown } }).payload?.properties
        ?? {};
      let props = (propsValue && typeof propsValue === "object")
        ? (propsValue as Record<string, unknown>)
        : { value: propsValue };
      if (prefix) props = { prefix, ...props };
      if (suffix) props = { ...props, suffix };

      if (type === "session.updated") {
        const sessionData = (props.session && typeof props.session === "object")
          ? (props.session as Record<string, unknown>)
          : props;
        
        return (
          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span className="badge">Event</span>
              <span className="badge" style={{ borderColor: "#34d399", color: "#34d399" }}>
                Session Updated
              </span>
            </div>
            <table className="table">
              <tbody>
                {Object.entries(sessionData).map(([key, value]) => (
                  <tr key={key}>
                    <td style={{ width: 160, color: "var(--muted)" }}>{key}</td>
                    <td>{renderValue(value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      }

      const typeColor = type.includes("error")
        ? "#f87171"
        : type.includes("command")
        ? "#fbbf24"
        : type.includes("file")
        ? "#38bdf8"
        : type.includes("session")
        ? "#34d399"
        : "#a78bfa";
      return (
        <div style={{ display: "grid", gap: 10 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className="badge">Event</span>
            <span className="badge" style={{ borderColor: typeColor, color: typeColor }}>
              {label}
            </span>
          </div>
          <table className="table">
            <tbody>
              {Object.entries(props).map(([key, value]) => (
                <tr key={key}>
                  <td style={{ width: 160, color: "var(--muted)" }}>{key}</td>
                  <td>{renderValue(value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }
  }

  const rows = (() => {
    if (parsed && typeof parsed === "object") {
      return Object.entries(parsed as Record<string, unknown>).map(([key, value]) => ({
        key,
        value
      }));
    }
    return [{ key: "value", value: parsed }];
  })();

  if (prefix || suffix) {
    if (prefix) rows.unshift({ key: "prefix", value: prefix });
    if (suffix) rows.push({ key: "suffix", value: suffix });
  }

  return (
    <table className="table" style={{ marginTop: 4 }}>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            <td className="log-detail-key">{row.key}</td>
            <td>{renderValue(row.value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
};
