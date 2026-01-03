import React from "react";
import { Badge } from "./Badge";
import { IconInfo, IconAlertTriangle, IconX } from "../lib/icons";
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
  highlightedLogRef?: string | null;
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
  onTaskClick,
  highlightedLogRef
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
          const isHighlighted = highlightedLogRef === `system-${l.id}`;
          
          let variant: "default" | "success" | "warning" | "error" | "info" = "default";
          let Icon = IconInfo;

          if (level.includes("error")) {
             variant = "error";
             Icon = IconX;
          } else if (level.includes("warn")) {
             variant = "warning";
             Icon = IconAlertTriangle;
          } else {
             variant = "info";
          }

          return (
            <div
              key={l.id}
              id={`system-log-${l.id}`}
              className={`system-log-row ${isHighlighted ? "log-highlight" : ""}`}
            >
              <div className="system-log-meta">
                <div className="system-log-time">{formatTimestamp(l.ts)}</div>
                <div className="system-log-pills">
                  <Badge variant={variant} icon={<Icon />}>
                    {formatTitle(l.level || "info")}
                  </Badge>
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
