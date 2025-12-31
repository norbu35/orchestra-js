import type { RefObject } from "react";
import ReactMarkdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

import type { Task } from "../lib/types";

type MessageThread = {
  id: string;
  text: string;
};

type MessagesPanelProps = {
  streamConnected: boolean;
  messageThreads: MessageThread[];
  runningTasks: Task[];
  messageTaskTab: string;
  setMessageTaskTab: (value: string) => void;
  messageTaskCounts: Record<string, number>;
  formatTaskTabLabel: (task: Task) => string;
  clearStream: () => void;
  messageFeedRef: RefObject<HTMLDivElement | null>;
  followMessages: boolean;
  setFollowMessages: (value: boolean | ((prev: boolean) => boolean)) => void;
};

export const MessagesPanel = ({
  streamConnected,
  messageThreads,
  runningTasks,
  messageTaskTab,
  setMessageTaskTab,
  messageTaskCounts,
  formatTaskTabLabel,
  clearStream,
  messageFeedRef,
  followMessages,
  setFollowMessages
}: MessagesPanelProps) => (
  <section className="panel resizable live-feed-panel">
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <h2 style={{ margin: 0 }}>Messages</h2>
          <span className={`live-indicator ${streamConnected ? "on" : "off"}`}>
            <span className="live-dot" />
            OpenCode
          </span>
          <span className="badge">{messageThreads.length}</span>
        </div>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button className="danger" onClick={clearStream}>
          <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
            <path
              fill="currentColor"
              d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
            />
          </svg>
          Clear OpenCode Events
        </button>
      </div>
    </div>
    <div className="chip-group" style={{ marginTop: 10 }}>
      <span className="chip-label">Running Tasks</span>
      <button
        className={`chip ${messageTaskTab === "all" ? "active" : ""}`}
        type="button"
        onClick={() => setMessageTaskTab("all")}
      >
        All
        <span className="chip-count">{messageTaskCounts.all}</span>
      </button>
      {runningTasks.map((task) => (
        <button
          key={task.id}
          className={`chip task-chip ${messageTaskTab === task.id ? "active" : ""}`}
          type="button"
          onClick={() => setMessageTaskTab(task.id)}
          title={`${task.id} — ${task.payload?.title || "Untitled"}`}
        >
          <span className="task-chip-label">{formatTaskTabLabel(task)}</span>
          <span className="chip-count">{messageTaskCounts[task.id] ?? 0}</span>
        </button>
      ))}
    </div>
    <div className="message-scroll" ref={messageFeedRef}>
      {messageThreads.length === 0 ? (
        <div className="notice">No messages yet.</div>
      ) : (
        <div className="message-document">
          {messageThreads.map((thread, idx) => {
            const isLive = streamConnected && idx === messageThreads.length - 1;
            if (isLive) {
              return (
                <div key={thread.id} className="message-chunk message-live">
                  <div className="message-live-content">
                    <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                      {thread.text}
                    </ReactMarkdown>
                  </div>
                  <span className="typing-cursor" aria-hidden="true" />
                </div>
              );
            }
            return (
              <div key={thread.id} className="message-chunk">
                <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                  {thread.text}
                </ReactMarkdown>
              </div>
            );
          })}
        </div>
      )}
    </div>
    <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
      <button
        className={`chip ${followMessages ? "active" : ""}`}
        onClick={() => {
          setFollowMessages((prev) => {
            const next = !prev;
            if (next) {
              requestAnimationFrame(() => {
                if (messageFeedRef.current) {
                  messageFeedRef.current.scrollTop = messageFeedRef.current.scrollHeight;
                }
              });
            }
            return next;
          });
        }}
        type="button"
      >
        Follow
      </button>
    </div>
  </section>
);
