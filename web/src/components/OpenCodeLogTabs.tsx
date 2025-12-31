import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

import { formatTitle } from "../lib/format";
import { buildPartRows, isStructuredPart } from "../lib/opencodeParts";
import type { OpenCodeLogViewProps } from "../lib/types";

export const OpenCodeLogTabs = ({
  prompt,
  latestText,
  parts,
  timedOut,
  error,
  renderValue
}: OpenCodeLogViewProps) => {
  const tabs = [
    latestText ? { id: "latest", label: "Latest Message" } : null,
    parts.length > 0 ? { id: "parts", label: `Message Parts (${parts.length})` } : null,
    prompt ? { id: "prompt", label: "Prompt" } : null
  ].filter(Boolean) as Array<{ id: "latest" | "parts" | "prompt"; label: string }>;
  const [activeTab, setActiveTab] = useState(tabs[0]?.id ?? "latest");

  useEffect(() => {
    if (!tabs.find((tab) => tab.id === activeTab) && tabs[0]) {
      setActiveTab(tabs[0].id);
    }
  }, [tabs, activeTab]);

  return (
    <div className="log-entry">
      {(timedOut || error) && (
        <div className="log-badges">
          {timedOut && <span className="badge status-pill status-blocked">Timed Out</span>}
          {error && <span className="badge status-pill status-blocked">Error</span>}
        </div>
      )}
      {error && <div className="log-message">{error}</div>}
      <div className="log-tabs">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`log-tab ${activeTab === tab.id ? "active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="log-tab-panel log-tab-panel-fill">
        {activeTab === "latest" && latestText && (
          <div className="log-markdown message-document">
            <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
              {latestText}
            </ReactMarkdown>
          </div>
        )}
        {activeTab === "prompt" && prompt && (
          <pre className="log-box">{prompt}</pre>
        )}
        {activeTab === "parts" && (
          <div className="chat-bubbles">
            {parts.map((part) => {
              const structuredTable = isStructuredPart(part.type)
                ? buildPartRows(part, renderValue)
                : null;
              return (
                <div
                  key={part.id}
                  className={`chat-bubble ${part.role === "user" ? "chat-user" : "chat-assistant"}`}
                >
                  <div className="chat-bubble-meta">
                    <span className="badge">{formatTitle(part.type)}</span>
                    {part.role && <span className="badge">{formatTitle(part.role)}</span>}
                  </div>
                  {structuredTable ? (
                    structuredTable
                  ) : part.text ? (
                    <div className="chat-bubble-text">
                      <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                        {part.text}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <pre className="log-box">{part.raw}</pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
