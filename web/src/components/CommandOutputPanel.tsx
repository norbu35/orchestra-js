import React from "react";
import { Badge } from "./Badge";
import { IconAlertTriangle, IconInfo, IconX } from "../lib/icons";
import { formatTimestamp, formatTitle } from "../lib/format";
import type { Log } from "../lib/types";

type CommandOutputPanelProps = {
  commandLogs: Log[];
  commandLogLimit: number;
  setCommandLogLimit: (value: number) => void;
  commandFilter: string;
  setCommandFilter: (value: string) => void;
  commandLevelFilter: string;
  setCommandLevelFilter: (value: string) => void;
  renderCommandLogMessage: (log: Log) => React.ReactElement;
  onExport: () => void;
  onTaskClick: (taskId: string) => void;
  highlightedLogRef?: string | null;
};

export const CommandOutputPanel = ({
  commandLogs,
  commandLogLimit,
  setCommandLogLimit,
  commandFilter,
  setCommandFilter,
  commandLevelFilter,
  setCommandLevelFilter,
  renderCommandLogMessage,
  onExport,
  onTaskClick,
  highlightedLogRef
}: CommandOutputPanelProps) => (
  <section className="panel" id="command-logs">
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
      <h2>Command Output</h2>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <select
          className="filter-input"
          value={commandLevelFilter}
          onChange={(e) => setCommandLevelFilter(e.target.value)}
        >
          <option value="all">All Levels</option>
          <option value="info">Info</option>
          <option value="warn">Warning</option>
          <option value="error">Error</option>
        </select>
        <select
          className="filter-input"
          value={commandLogLimit}
          onChange={(e) => setCommandLogLimit(Number(e.target.value))}
        >
          {[50, 120, 200].map((count) => (
            <option key={count} value={count}>
              Last {count}
            </option>
          ))}
        </select>
        <input
          className="filter-input"
          placeholder="Filter command output..."
          value={commandFilter}
          onChange={(e) => setCommandFilter(e.target.value)}
        />
        <button className="chip" onClick={onExport} type="button">
          Export
        </button>
      </div>
    </div>
    <div className="system-log-scroll">
      <div className="system-log-list">
        {commandLogs.slice(0, commandLogLimit).length === 0 && (
          <div className="notice">No command output yet.</div>
        )}
        {commandLogs.slice(0, commandLogLimit).map((l) => {
          const level = (l.level || "info").toLowerCase();
          const isHighlighted = highlightedLogRef === `command-${l.id}`;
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
              id={`command-log-${l.id}`}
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
              <div className="system-log-body">{renderCommandLogMessage(l)}</div>
            </div>
          );
        })}
      </div>
    </div>
  </section>
);
