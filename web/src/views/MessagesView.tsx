import { useRef, useState, useEffect } from "react";
import { MessagesPanel } from "../components/MessagesPanel";
import { useAutoScroll } from "../hooks/useAutoScroll";
import { useMessageThreads } from "../hooks/useMessageThreads";
import type { OpencodeEvent, Task } from "../lib/types";
import { addMessageEvent } from "../services/api";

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

  useEffect(() => {
    const sendMessageEvents = async () => {
      for (const event of opencodeEvents.slice(-20)) {
        if (event.type === "message.updated") {
          const parsed = JSON.parse(event.raw);
          const payload = parsed?.payload;
          const info = payload?.info;
          const messageId = info?.id;
          const role = info?.role;
          const agent = info?.agent || info?.mode;
          const content = payload?.content || payload?.delta || "";
          const sessionId = parsed?.directory;
          const taskId = event.directory;

          if (messageId && (role === "user" || role === "assistant")) {
            try {
              await addMessageEvent({
                task_id: taskId || null,
                session_id: sessionId || null,
                message_id: messageId,
                role,
                agent_name: agent || null,
                content: typeof content === "string" ? content : null,
                message_type: event.type,
                done: false,
              });
            } catch (err) {
              console.error("Failed to send message event:", err);
            }
          }
        }
      }
    };

    const timer = setTimeout(sendMessageEvents, 1000);
    return () => clearTimeout(timer);
  }, [opencodeEvents]);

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
