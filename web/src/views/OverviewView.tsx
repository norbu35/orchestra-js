import { useState } from "react";
import { TaskBoardSection } from "../components/TaskBoardSection";
import type { Task } from "../lib/types";

type ActiveTaskCard = {
  id: string;
  title: string;
  agent: string;
  phaseStatus: string;
  summary: string;
  lastUpdatedAt: string;
  lastUpdatedAgo: string;
  elapsed: string;
  progress: number;
};

type OverviewViewProps = {
  tasks: Task[];
  activeTaskCards: ActiveTaskCard[];
  retryTask: (taskId: string) => void;
  viewLogsForTask: (taskId: string) => void;
  viewTimelineForTask: (taskId: string, highlightEventId?: string | null) => void;
  viewBlockedDetails: (taskId: string) => void;
  blockedEventIdByTask: Record<string, string | null>;
};

export const OverviewView = ({
  tasks,
  activeTaskCards,
  retryTask,
  viewLogsForTask,
  viewTimelineForTask,
  viewBlockedDetails,
  blockedEventIdByTask
}: OverviewViewProps) => {
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});

  const toggleTaskDetails = (taskId: string) => {
    setExpandedTasks((prev) => ({ ...prev, [taskId]: !prev[taskId] }));
  };

  return (
    <TaskBoardSection
      tasks={tasks}
      activeTaskCards={activeTaskCards}
      expandedTasks={expandedTasks}
      toggleTaskDetails={toggleTaskDetails}
      retryTask={retryTask}
      viewLogsForTask={viewLogsForTask}
      viewTimelineForTask={viewTimelineForTask}
      viewBlockedDetails={viewBlockedDetails}
      blockedEventIdByTask={blockedEventIdByTask}
    />
  );
};
