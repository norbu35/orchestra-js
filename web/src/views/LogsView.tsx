import { useMemo, useRef, useState } from "react";
import { AgentLogsPanel } from "../components/AgentLogsPanel";
import { CommandOutputPanel } from "../components/CommandOutputPanel";
import { SystemLogsPanel } from "../components/SystemLogsPanel";
import { TimelineView } from "../components/TimelineView";
import { useAutoScroll } from "../hooks/useAutoScroll";
import { useLogFiltering } from "../hooks/useLogFiltering";
import { formatAgentFilterLabel, sortFilterEntries } from "../lib/format";
import { exportAgentLogs, exportSystemLogs } from "../lib/exportUtils";
import { getAgentLogTokenSummary } from "../lib/logParsing";
import { renderAgentLogMessage, renderCommandLogMessage, renderSystemLogMessage } from "../lib/logRenderers";
import { tryParseJson } from "../lib/jsonUtils";
import type { Log, Task, TaskTimelineEvent } from "../lib/types";

type LogsViewProps = {
  logs: Log[];
  agentLogs: Log[];
  tasks: Task[];
  selectedTimelineTask: string | null;
  setSelectedTimelineTask: (taskId: string | null) => void;
  timelineEvents: TaskTimelineEvent[];
  highlightedTimelineEventId: string | null;
  setHighlightedTimelineEventId: (eventId: string | null) => void;
  jumpToLog: (logRef: string, taskId?: string | null) => void;
  highlightedLogRef: string | null;
  agentLogFilter: string;
  setAgentLogFilter: (filter: string) => void;
  onTaskClick: (taskId: string) => void;
  clearLogs: () => void;
};

export const LogsView = ({
  logs,
  agentLogs,
  tasks,
  selectedTimelineTask,
  setSelectedTimelineTask,
  timelineEvents,
  highlightedTimelineEventId,
  setHighlightedTimelineEventId,
  jumpToLog,
  highlightedLogRef,
  agentLogFilter,
  setAgentLogFilter,
  onTaskClick,
  clearLogs
}: LogsViewProps) => {
  const [logFilter, setLogFilter] = useState("");
  const [logLimit, setLogLimit] = useState(120);
  const [logLevelFilter, setLogLevelFilter] = useState<string>("all");
  const [onlyAlerts, setOnlyAlerts] = useState(false);
  const [commandFilter, setCommandFilter] = useState("");
  const [commandLogLimit, setCommandLogLimit] = useState(120);
  const [commandLevelFilter, setCommandLevelFilter] = useState<string>("all");
  const [agentLogLimit, setAgentLogLimit] = useState(120);
  const [agentTypeFilters, setAgentTypeFilters] = useState<Record<string, boolean>>({});
  const [agentNameFilters, setAgentNameFilters] = useState<Record<string, boolean>>({});
  const [agentModelFilters, setAgentModelFilters] = useState<Record<string, boolean>>({});
  const [showAdvancedLogs, setShowAdvancedLogs] = useState(false);
  const [followAgentLogs, setFollowAgentLogs] = useState(true);
  const agentLogsRef = useRef<HTMLDivElement | null>(null);

  const { commandLogs, systemLogs } = useMemo(() => {
    const command: Log[] = [];
    const system: Log[] = [];
    for (const log of logs) {
      const parsed = tryParseJson(log.message)?.value;
      const parsedObj = parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
      const event = parsedObj && typeof parsedObj.event === "string" ? parsedObj.event : "";
      if (event === "tool.command.result") {
        command.push(log);
      } else {
        system.push(log);
      }
    }
    return { commandLogs: command, systemLogs: system };
  }, [logs]);

  const filteredCommandLogs = useMemo(() => {
    const needle = commandFilter.trim().toLowerCase();
    let base = commandLogs;
    if (commandLevelFilter !== "all") {
      base = base.filter((l) => (l.level || "info").toLowerCase() === commandLevelFilter);
    }
    if (!needle) return base;
    return base.filter((l) =>
      `${l.ts} ${l.task_id ?? ""} ${l.level ?? ""} ${l.message}`.toLowerCase().includes(needle)
    );
  }, [commandLogs, commandFilter, commandLevelFilter]);

  const {
    filteredLogs,
    orderedAgentLogs,
    agentFilterCounts,
    setAllAgentFilters
  } = useLogFiltering(
    systemLogs,
    agentLogs,
    agentLogFilter,
    logFilter,
    logLevelFilter,
    onlyAlerts,
    logLimit,
    agentLogLimit,
    agentTypeFilters,
    setAgentTypeFilters,
    agentNameFilters,
    setAgentNameFilters,
    agentModelFilters,
    setAgentModelFilters
  );

  useAutoScroll(agentLogsRef, [orderedAgentLogs.length], followAgentLogs, "top");

  const handleExportSystemLogs = () => {
    exportSystemLogs(filteredLogs);
  };

  const handleExportCommandLogs = () => {
    exportSystemLogs(filteredCommandLogs);
  };

  const handleExportAgentLogs = () => {
    // Note: Exporting filtered logs based on current filters, not just ordered ones
    // We might want to expose filteredAgentLogs from the hook if needed for full export
    // But typically export follows what's visible or the filtered set.
    // For now passing orderedAgentLogs is close enough or I can expose filteredAgentLogs
    exportAgentLogs(orderedAgentLogs); 
  };

  return (
    <>
      {selectedTimelineTask && (
        <TimelineView
          taskId={selectedTimelineTask}
          taskTitle={tasks.find(t => t.id === selectedTimelineTask)?.payload?.title || "Unknown"}
          events={timelineEvents}
          onClose={() => {
            setSelectedTimelineTask(null);
            setHighlightedTimelineEventId(null);
          }}
          onJumpToLog={jumpToLog}
          highlightedEventId={highlightedTimelineEventId}
        />
      )}
      <CommandOutputPanel
        commandLogs={filteredCommandLogs}
        commandLogLimit={commandLogLimit}
        setCommandLogLimit={setCommandLogLimit}
        commandFilter={commandFilter}
        setCommandFilter={setCommandFilter}
        commandLevelFilter={commandLevelFilter}
        setCommandLevelFilter={setCommandLevelFilter}
        renderCommandLogMessage={renderCommandLogMessage}
        onExport={handleExportCommandLogs}
        onTaskClick={onTaskClick}
        highlightedLogRef={highlightedLogRef}
      />
      <SystemLogsPanel
        filteredLogs={filteredLogs}
        logLimit={logLimit}
        setLogLimit={setLogLimit}
        logFilter={logFilter}
        setLogFilter={setLogFilter}
        logLevelFilter={logLevelFilter}
        setLogLevelFilter={setLogLevelFilter}
        onlyAlerts={onlyAlerts}
        setOnlyAlerts={setOnlyAlerts}
        renderSystemLogMessage={renderSystemLogMessage}
        onExport={handleExportSystemLogs}
        onTaskClick={onTaskClick}
        highlightedLogRef={highlightedLogRef}
      />
      <AgentLogsPanel
        agentLogFilter={agentLogFilter}
        setAgentLogFilter={setAgentLogFilter}
        agentLogLimit={agentLogLimit}
        setAgentLogLimit={setAgentLogLimit}
        clearLogs={clearLogs}
        agentFilterCounts={agentFilterCounts}
        agentTypeFilters={agentTypeFilters}
        setAgentTypeFilters={setAgentTypeFilters}
        agentNameFilters={agentNameFilters}
        setAgentNameFilters={setAgentNameFilters}
        agentModelFilters={agentModelFilters}
        setAgentModelFilters={setAgentModelFilters}
        setAllAgentFilters={setAllAgentFilters}
        sortFilterEntries={sortFilterEntries}
        formatAgentFilterLabel={formatAgentFilterLabel}
        orderedAgentLogs={orderedAgentLogs}
        getAgentLogTokenSummary={getAgentLogTokenSummary}
        renderAgentLogMessage={renderAgentLogMessage}
        agentLogsRef={agentLogsRef}
        followAgentLogs={followAgentLogs}
        setFollowAgentLogs={setFollowAgentLogs}
        onExport={handleExportAgentLogs}
        onTaskClick={onTaskClick}
        showAdvanced={showAdvancedLogs}
        setShowAdvanced={setShowAdvancedLogs}
        highlightedLogRef={highlightedLogRef}
      />
    </>
  );
};
