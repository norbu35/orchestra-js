import React from "react";
import { formatTimestamp, formatTitle } from "../lib/format";
import type { Log } from "../lib/types";

type SystemLogsPanelProps = {
  filteredLogs: Log[];
  logLimit: number;
  setLogLimit: (value: number) => void;
  logFilter: string;
  setLogFilter: (value: string) => void;
  logLevelFilter: string;
  setLogLevelFilter: (value: string) => void;
  onlyAlerts: boolean;
  setOnlyAlerts: (value: boolean | ((prev: boolean) => boolean)) => void;
  renderSystemLogMessage: (log: Log, options?: { showTaskBadge?: boolean }) => React.ReactElement;
  onExport: () => void;
  onTaskClick: (taskId: string) => void;
};

export const SystemLogsPanel = ({
  filteredLogs,
  logLimit,
  setLogLimit,
  logFilter,
  setLogFilter,
  logLevelFilter,
  setLogLevelFilter,
  onlyAlerts,
  setOnlyAlerts,
  renderSystemLogMessage,
  onExport,
  onTaskClick
}: SystemLogsPanelProps) => (
  <section className="panel" id="system-logs">
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
      <h2>System Logs</h2>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button
          className={`chip ${onlyAlerts ? "active" : ""}`}
          onClick={() => setOnlyAlerts((prev) => !prev)}
          type="button"
        >
          Alerts Only
        </button>
        <select
          className="filter-input"
          value={logLevelFilter}
          onChange={(e) => setLogLevelFilter(e.target.value)}
        >
          <option value="all">All Levels</option>
          <option value="debug">Debug</option>
          <option value="info">Info</option>
          <option value="warn">Warning</option>
          <option value="error">Error</option>
        </select>
        <select
          className="filter-input"
          value={logLimit}
          onChange={(e) => setLogLimit(Number(e.target.value))}
        >
          {[50, 120, 200].map((count) => (
            <option key={count} value={count}>
              Last {count}
            </option>
          ))}
        </select>
        <input
          className="filter-input"
          placeholder="Filter system logs..."
          value={logFilter}
          onChange={(e) => setLogFilter(e.target.value)}
        />
        <button className="chip" onClick={onExport} type="button">
          Export
        </button>
      </div>
    </div>
    <div className="system-log-scroll">
      <div className="system-log-list">
        {filteredLogs.slice(0, logLimit).length === 0 && (
          <div className="notice">No system logs yet.</div>
        )}
        {filteredLogs.slice(0, logLimit).map((l) => {
          const level = (l.level || "info").toLowerCase();
          const levelColor =
            level.includes("error")
              ? "#f87171"
              : level.includes("warn")
              ? "#fbbf24"
              : "#38bdf8";
          return (
            <div key={l.id} className="system-log-row">
              <div className="system-log-meta">
                <div className="system-log-time">{formatTimestamp(l.ts)}</div>
                <div className="system-log-pills">
                  <span className="badge" style={{ borderColor: levelColor, color: levelColor }}>
                    {formatTitle(l.level || "info")}
                  </span>
                  {l.task_id && (
                    <a
                      href="#"
                      className="task-id-link"
                      onClick={(e) => {
                        e.preventDefault();
                        onTaskClick(l.task_id!);
                      }}
                    >
                      Task {l.task_id}
                    </a>
                  )}
                </div>
              </div>
              <div className="system-log-body">{renderSystemLogMessage(l, { showTaskBadge: false })}</div>
            </div>
          );
        })}
      </div>
    </div>
  </section>
);
