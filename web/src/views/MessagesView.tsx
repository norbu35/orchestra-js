import { useRef, useState } from "react";
import { MessagesPanel } from "../components/MessagesPanel";
import { useAutoScroll } from "../hooks/useAutoScroll";
import { useMessageThreads } from "../hooks/useMessageThreads";
import type { OpencodeEvent, Task } from "../lib/types";

type MessagesViewProps = {
  streamConnected: boolean;
  opencodeEvents: OpencodeEvent[];
  tasks: Task[];
  clearStream: () => void;
};

export const MessagesView = ({
  streamConnected,
  opencodeEvents,
  tasks,
  clearStream
}: MessagesViewProps) => {
  const [followMessages, setFollowMessages] = useState(true);
  const messageFeedRef = useRef<HTMLDivElement | null>(null);

  const {
    messageThreads,
    runningTasks,
    messageTaskTab,
    setMessageTaskTab,
    messageTaskCounts
  } = useMessageThreads(opencodeEvents, tasks);

  useAutoScroll(messageFeedRef, [messageThreads.length], followMessages);

  const formatTaskTabLabel = (task: Task) => {
    const title = task.payload?.title || "Untitled";
    const base = `${task.id} — ${title}`;
    if (base.length <= 40) return base;
    return `${base.slice(0, 37)}...`;
  };

  return (
    <MessagesPanel
      streamConnected={streamConnected}
      messageThreads={messageThreads}
      runningTasks={runningTasks}
      messageTaskTab={messageTaskTab}
      setMessageTaskTab={setMessageTaskTab}
      messageTaskCounts={messageTaskCounts}
      formatTaskTabLabel={formatTaskTabLabel}
      clearStream={clearStream}
      messageFeedRef={messageFeedRef}
      followMessages={followMessages}
      setFollowMessages={setFollowMessages}
    />
  );
};
