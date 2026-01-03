import type { Log, OpencodeEvent } from "./types";

export const exportToJSON = (data: unknown, filename: string) => {
  const json = JSON.stringify(data, null, 2);
  const blob = new Blob([json], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${filename}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
};

export const exportToCSV = (logs: Log[], filename: string) => {
  const headers = ["Timestamp", "Task ID", "Level", "Source", "Message"];
  const rows = logs.map(log => [
    log.ts,
    log.task_id || "",
    log.level || "",
    log.source || "",
    log.message.replace(/"/g, '""')
  ]);

  const csvContent = [
    headers.join(","),
    ...rows.map(row => row.map(cell => `"${cell}"`).join(","))
  ].join("\n");

  const blob = new Blob([csvContent], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${filename}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
};

export const exportSystemLogs = (logs: Log[]) => {
  const timestamp = new Date().toISOString().slice(0, 19).replace(/:/g, "-");
  exportToJSON(
    {
      exportTime: new Date().toISOString(),
      count: logs.length,
      logs: logs.map(log => ({
        id: log.id,
        timestamp: log.ts,
        taskId: log.task_id,
        level: log.level,
        message: log.message
      }))
    },
    `system-logs-${timestamp}`
  );
};

export const exportAgentLogs = (logs: Log[]) => {
  const timestamp = new Date().toISOString().slice(0, 19).replace(/:/g, "-");
  exportToCSV(logs, `agent-logs-${timestamp}`);
};

export const exportOpencodeEvents = (events: OpencodeEvent[]) => {
  const timestamp = new Date().toISOString().slice(0, 19).replace(/:/g, "-");
  exportToJSON(
    {
      exportTime: new Date().toISOString(),
      count: events.length,
      events: events
    },
    `opencode-events-${timestamp}`
  );
};

export const exportIncidentReport = (
  incidents: unknown[],
  logs: Log[],
  agentLogs: Log[]
) => {
  const timestamp = new Date().toISOString().slice(0, 19).replace(/:/g, "-");
  exportToJSON(
    {
      exportTime: new Date().toISOString(),
      incidents,
      relatedLogs: logs.length,
      relatedAgentLogs: agentLogs.length
    },
    `incident-report-${timestamp}`
  );
};
