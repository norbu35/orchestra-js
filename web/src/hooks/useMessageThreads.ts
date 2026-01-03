import { useEffect, useMemo, useState } from "react";

import type { OpencodeEvent, Task } from "../lib/types";
import { formatTitle } from "../lib/format";
import { tryParseJson } from "../lib/jsonUtils";
import { readSessionId, readTaskId } from "../lib/opencode";

const AGENT_LABELS: Record<string, string> = {
  artisan: "Artisan",
  inquisitor: "Inquisitor",
  surgeon: "Surgeon",
  saboteur: "Saboteur",
  sabateur: "Saboteur",
  scribe: "Scribe",
  strategist: "Strategist",
  architect: "Architect",
  oracle: "Oracle",
  surveyor: "Surveyor"
};

const formatAgentLabel = (value: string | null | undefined): string => {
  if (!value) return "Assistant";
  const normalized = value.trim().replace(/^@/, "").toLowerCase();
  if (!normalized) return "Assistant";
  return AGENT_LABELS[normalized] ?? formatTitle(normalized);
};

type MessageThread = {
  id: string;
  text: string;
  role: "user" | "assistant" | "unknown";
  agent: string;
  kind: "message" | "tool" | "file" | "command";
  done: boolean;
};

type MessageItem = MessageThread & {
  taskId: string | null;
  firstSeq: number;
  updatedSeq: number;
  firstAt: string;
  updatedAt: string;
  chunks: number;
};

export const useMessageThreads = (opencodeEvents: OpencodeEvent[], tasks: Task[]) => {
  const messageDeltaEvents = useMemo(() => {
    const messageTypes = new Set([
      "message.updated",
      "message.part.updated",
      "response.output_text.delta",
      "response.output_text.done",
      "content_block_delta"
    ]);
    return [...opencodeEvents]
      .filter((event) => messageTypes.has(event.type))
      .sort((a, b) => {
        const aSeq = typeof a.seq === "number" ? a.seq : 0;
        const bSeq = typeof b.seq === "number" ? b.seq : 0;
        if (aSeq !== bSeq) return aSeq - bSeq;
        return 0;
      });
  }, [opencodeEvents]);

  const runningTasks = useMemo(
    () => tasks.filter((task) =>
      task.status === "in_progress" || task.current_phase_status === "in_progress"
    ),
    [tasks]
  );
  const runningTaskIds = useMemo(() => runningTasks.map((task) => task.id), [runningTasks]);
  const [messageTaskTab, setMessageTaskTab] = useState<string>("all");

  useEffect(() => {
    if (messageTaskTab !== "all" && !runningTaskIds.includes(messageTaskTab)) {
      setMessageTaskTab("all");
    }
  }, [messageTaskTab, runningTaskIds]);

  const sessionTaskMap = useMemo(() => {
    const map = new Map<string, string>();
    opencodeEvents.forEach((event) => {
      const parsed = tryParseJson(event.raw)?.value;
      if (!parsed || typeof parsed !== "object") return;
      const taskId = readTaskId(parsed);
      const sessionId = readSessionId(parsed);
      if (taskId && sessionId) {
        map.set(sessionId, taskId);
      }
    });
    return map;
  }, [opencodeEvents]);

  const messageRoleMap = useMemo(() => {
    const map = new Map<string, "user" | "assistant">();
    opencodeEvents.forEach((event) => {
      if (event.type !== "message.updated") return;
      const parsed = tryParseJson(event.raw)?.value;
      if (!parsed || typeof parsed !== "object") return;
      const base = parsed as Record<string, unknown>;
      const payloadObj =
        base.payload && typeof base.payload === "object"
          ? (base.payload as Record<string, unknown>)
          : {};
      const props =
        (base.properties && typeof base.properties === "object"
          ? (base.properties as Record<string, unknown>)
          : null) ??
        (payloadObj.properties && typeof payloadObj.properties === "object"
          ? (payloadObj.properties as Record<string, unknown>)
          : null);
      const info =
        props && typeof props.info === "object"
          ? (props.info as Record<string, unknown>)
          : null;
      const messageId = typeof info?.id === "string" ? info.id : null;
      const role = typeof info?.role === "string" ? info.role : null;
      if (messageId && (role === "user" || role === "assistant")) {
        map.set(messageId, role);
      }
    });
    return map;
  }, [opencodeEvents]);

  const messageAgentMap = useMemo(() => {
    const map = new Map<string, string>();
    opencodeEvents.forEach((event) => {
      if (event.type !== "message.updated") return;
      const parsed = tryParseJson(event.raw)?.value;
      if (!parsed || typeof parsed !== "object") return;
      const base = parsed as Record<string, unknown>;
      const payloadObj =
        base.payload && typeof base.payload === "object"
          ? (base.payload as Record<string, unknown>)
          : {};
      const props =
        (base.properties && typeof base.properties === "object"
          ? (base.properties as Record<string, unknown>)
          : null) ??
        (payloadObj.properties && typeof payloadObj.properties === "object"
          ? (payloadObj.properties as Record<string, unknown>)
          : null);
      const info =
        props && typeof props.info === "object"
          ? (props.info as Record<string, unknown>)
          : null;
      const messageId = typeof info?.id === "string" ? info.id : null;
      const agent =
        (typeof info?.agent === "string" ? (info.agent as string) : null)
        ?? (typeof info?.mode === "string" ? (info.mode as string) : null);
      if (messageId && agent && agent.trim()) {
        map.set(messageId, agent.trim());
      }
    });
    return map;
  }, [opencodeEvents]);

  const messageDoneMap = useMemo(() => {
    const map = new Map<string, boolean>();
    const doneTypes = new Set(["response.output_text.done", "response.completed"]);

    const extractMessageId = (event: OpencodeEvent): string | null => {
      const parsedResult = tryParseJson(event.raw);
      const payload = parsedResult?.value;
      const base =
        payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
      const payloadObj =
        base.payload && typeof base.payload === "object"
          ? (base.payload as Record<string, unknown>)
          : {};
      const props =
        (base.properties as Record<string, unknown> | undefined) ??
        (payloadObj.properties as Record<string, unknown> | undefined) ??
        payloadObj ??
        base;
      const partObj =
        (props as Record<string, unknown>).part ??
        (payloadObj as Record<string, unknown>).part ??
        (base as Record<string, unknown>).part;

      const readMessageId = (value: unknown): string | null => {
        if (typeof value === "string" && value.trim()) return value.trim();
        if (value && typeof value === "object") {
          const obj = value as Record<string, unknown>;
          for (const key of [
            "message_id",
            "messageId",
            "messageID",
            "item_id",
            "itemId",
            "response_id",
            "responseId",
            "responseID",
            "output_id",
            "outputId",
            "run_id",
            "runId",
            "conversation_id",
            "conversationId"
          ]) {
            const got = readMessageId(obj[key]);
            if (got) return got;
          }
        }
        return null;
      };

      return (
        readMessageId(partObj) ??
        readMessageId((props as Record<string, unknown>).message) ??
        readMessageId((payloadObj as Record<string, unknown>).message) ??
        readMessageId(payloadObj) ??
        readMessageId(base) ??
        (readSessionId(partObj) ? `session:${readSessionId(partObj)}` : null) ??
        (readSessionId(payloadObj) ? `session:${readSessionId(payloadObj)}` : null) ??
        (readSessionId(base) ? `session:${readSessionId(base)}` : null) ??
        event.id
      );
    };

    opencodeEvents.forEach((event) => {
      if (event.type === "message.updated") {
        const parsed = tryParseJson(event.raw)?.value;
        if (!parsed || typeof parsed !== "object") return;
        const base = parsed as Record<string, unknown>;
        const payloadObj =
          base.payload && typeof base.payload === "object"
            ? (base.payload as Record<string, unknown>)
            : {};
        const props =
          (base.properties && typeof base.properties === "object"
            ? (base.properties as Record<string, unknown>)
            : null) ??
          (payloadObj.properties && typeof payloadObj.properties === "object"
            ? (payloadObj.properties as Record<string, unknown>)
            : null);
        const info =
          props && typeof props.info === "object"
            ? (props.info as Record<string, unknown>)
            : null;
        const messageId = typeof info?.id === "string" ? info.id : null;
        const timeObj =
          info?.time && typeof info.time === "object" ? (info.time as Record<string, unknown>) : null;
        const completed = timeObj ? timeObj.completed : null;
        if (
          messageId &&
          (typeof completed === "number" || (typeof completed === "string" && completed.trim()))
        ) {
          map.set(messageId, true);
        }
        return;
      }

      if (!doneTypes.has(event.type)) return;
      const messageId = extractMessageId(event);
      if (messageId) {
        map.set(messageId, true);
      }
    });

    return map;
  }, [opencodeEvents]);

  const resolveEventTaskId = (event: OpencodeEvent) => {
    const parsed = tryParseJson(event.raw)?.value;
    if (!parsed || typeof parsed !== "object") return null;
    const direct = readTaskId(parsed);
    if (direct) return direct;
    const sessionId = readSessionId(parsed);
    if (sessionId) return sessionTaskMap.get(sessionId) ?? null;
    return null;
  };

  const extractMessageDelta = (event: OpencodeEvent) => {
    const parsedResult = tryParseJson(event.raw);
    const payload = parsedResult?.value;
    const base =
      payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
    const payloadObj = (base.payload && typeof base.payload === "object")
      ? (base.payload as Record<string, unknown>)
      : {};
    const props =
      (base.properties as Record<string, unknown> | undefined)
      ?? (payloadObj.properties as Record<string, unknown> | undefined)
      ?? payloadObj
      ?? base;
    const partObj =
      (props as Record<string, unknown>).part
      ?? (payloadObj as Record<string, unknown>).part
      ?? (base as Record<string, unknown>).part;

    const readMessageId = (value: unknown): string | null => {
      if (typeof value === "string" && value.trim()) return value.trim();
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of [
          "message_id",
          "messageId",
          "messageID",
          "item_id",
          "itemId",
          "response_id",
          "responseId",
          "responseID",
          "output_id",
          "outputId",
          "run_id",
          "runId",
          "conversation_id",
          "conversationId"
        ]) {
          const got = readMessageId(obj[key]);
          if (got) return got;
        }
      }
      return null;
    };

    const readPartId = (value: unknown): string | null => {
      if (typeof value === "string" && value.trim()) return value.trim();
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of ["part_id", "partId", "partID", "content_id", "contentId", "id"]) {
          const got = readPartId(obj[key]);
          if (got) return got;
        }
      }
      return null;
    };

    const readIndex = (value: unknown): number | null => {
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim()) {
        const num = Number(value);
        if (Number.isFinite(num)) return num;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const key of ["content_index", "contentIndex", "index", "part_index", "partIndex"]) {
          const got = readIndex(obj[key]);
          if (got !== null) return got;
        }
      }
      return null;
    };

    const readTextFromPart = (value: unknown): string | null => {
      if (typeof value === "string") return value;
      if (Array.isArray(value)) {
        const parts = value
          .map((item) => readTextFromPart(item))
          .filter((item): item is string => Boolean(item));
        return parts.length ? parts.join("") : null;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        const partType = typeof obj.type === "string" ? obj.type : "";
        if (partType && !partType.includes("text")) return null;
        if (typeof obj.text === "string") return obj.text;
        if (typeof obj.delta === "string") return obj.delta;
        if (typeof obj.value === "string") return obj.value;
        if (obj.delta && typeof obj.delta === "object") {
          const deltaObj = obj.delta as Record<string, unknown>;
          if (typeof deltaObj.text === "string") return deltaObj.text;
        }
        if (Array.isArray(obj.content)) {
          return readTextFromPart(obj.content);
        }
      }
      return null;
    };

    const messageId =
      readMessageId(partObj)
      ?? readMessageId((props as Record<string, unknown>).message)
      ?? readMessageId((payloadObj as Record<string, unknown>).message)
      ?? readMessageId(payloadObj)
      ?? readMessageId(base)
      ?? (readSessionId(partObj) ? `session:${readSessionId(partObj)}` : null)
      ?? (readSessionId(payloadObj) ? `session:${readSessionId(payloadObj)}` : null)
      ?? (readSessionId(base) ? `session:${readSessionId(base)}` : null)
      ?? event.id;

    const partId =
      readPartId(partObj)
      ?? readPartId((props as Record<string, unknown>).content_part)
      ?? readPartId((props as Record<string, unknown>).contentPart)
      ?? readPartId((payloadObj as Record<string, unknown>).part)
      ?? null;

    const partIndex =
      readIndex(props)
      ?? readIndex(partObj)
      ?? readIndex(payloadObj)
      ?? readIndex((payloadObj as Record<string, unknown>).part)
      ?? readIndex(base)
      ?? null;

    let mode: "append" | "replace" = "append";
    let deltaText: string | null = null;

    const deltaValue =
      (props as Record<string, unknown>).delta
      ?? (partObj as Record<string, unknown> | undefined)?.delta
      ?? (payloadObj as Record<string, unknown>).delta
      ?? (base as Record<string, unknown>).delta;
    const deltaFromDelta = readTextFromPart(deltaValue);
    if (deltaFromDelta) {
      deltaText = deltaFromDelta;
    }

    if (!deltaText) {
      const contentText =
        readTextFromPart((props as Record<string, unknown>).content)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).content)
        ?? readTextFromPart(partObj)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).part)
        ?? readTextFromPart((props as Record<string, unknown>).text)
        ?? readTextFromPart((payloadObj as Record<string, unknown>).text);
      if (contentText) {
        deltaText = contentText;
        mode = "replace";
      }
    }

    if (!deltaText) return null;

    const partKey = partId ?? (partIndex !== null ? `index:${partIndex}` : "content:0");
    return { messageId, partKey, partIndex, deltaText, mode };
  };

  const messageBlocks = useMemo<MessageItem[]>(() => {
    const map = new Map<
      string,
      {
        id: string;
        role: "user" | "assistant" | "unknown";
        taskId: string | null;
        updatedAt: string;
        firstAt: string;
        firstSeq: number;
        updatedSeq: number;
        chunks: number;
        parts: Map<string, { key: string; index: number | null; text: string; order: number; lastSeq: number }>;
        nextOrder: number;
      }
    >();
    const inferRoleFromText = (value: string): "user" | "assistant" | "unknown" => {
      const trimmed = value.trim();
      if (!trimmed) return "unknown";
      if (trimmed.startsWith("@")) return "user";
      if (trimmed.startsWith("You are ")) return "user";
      return "assistant";
    };
    const normalizeStreamingText = (text: string) => {
      if (!text) return text;
      const lines = text.split(/\r?\n/);
      while (lines.length && !lines[lines.length - 1].trim()) {
        lines.pop();
      }
      const paragraphs: string[] = [];
      let current: string[] = [];
      let inCodeBlock = false;
      const flush = () => {
        if (current.length) {
          paragraphs.push(current.join(" "));
          current = [];
        }
      };
      const isStructural = (value: string) =>
        /^(\s*[-*+]\s+|\s*\d+\.\s+|\s*>|\s*#{1,6}\s+|\s*\|)/.test(value);

      for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed.startsWith("```")) {
          flush();
          paragraphs.push(line);
          inCodeBlock = !inCodeBlock;
          continue;
        }
        if (inCodeBlock) {
          paragraphs.push(line);
          continue;
        }
        if (!trimmed) {
          flush();
          paragraphs.push("");
          continue;
        }
        if (isStructural(trimmed)) {
          flush();
          paragraphs.push(line);
          continue;
        }
        current.push(trimmed);
      }
      flush();
      return paragraphs.join("\n");
    };
    const applyDelta = (prev: string, incoming: string, mode: "append" | "replace") => {
      if (mode === "replace") return incoming;
      if (!prev) return incoming;
      if (incoming.startsWith(prev)) return incoming;
      if (prev.endsWith(incoming)) return prev;
      const maxOverlap = Math.min(prev.length, incoming.length);
      for (let i = maxOverlap; i > 0; i -= 1) {
        if (prev.slice(-i) === incoming.slice(0, i)) {
          return prev + incoming.slice(i);
        }
      }
      return prev + incoming;
    };
    for (const event of messageDeltaEvents) {
      const delta = extractMessageDelta(event);
      if (!delta) continue;
      const seq = typeof event.seq === "number" ? event.seq : 0;
      const existing = map.get(delta.messageId) ?? {
        id: delta.messageId,
        role: "unknown",
        taskId: null,
        updatedAt: event.ts,
        firstAt: event.ts,
        firstSeq: seq,
        updatedSeq: seq,
        chunks: 0,
        parts: new Map(),
        nextOrder: 0
      };
      const resolvedTaskId = resolveEventTaskId(event);
      if (!existing.taskId && resolvedTaskId) {
        existing.taskId = resolvedTaskId;
      }
      const part = existing.parts.get(delta.partKey) ?? {
        key: delta.partKey,
        index: delta.partIndex ?? null,
        text: "",
        order: existing.nextOrder++,
        lastSeq: -1
      };
      if (seq < part.lastSeq) {
        continue;
      }
      part.text = applyDelta(part.text, delta.deltaText, delta.mode);
      part.lastSeq = seq;
      existing.parts.set(delta.partKey, part);
      existing.updatedAt = event.ts;
      existing.updatedSeq = Math.max(existing.updatedSeq, seq);
      existing.chunks += 1;
      map.set(delta.messageId, existing);
    }
    return Array.from(map.values())
      .map((thread) => {
        const parts = Array.from(thread.parts.values()).sort((a, b) => {
          if (a.index !== null && b.index !== null) return a.index - b.index;
          if (a.index !== null) return -1;
          if (b.index !== null) return 1;
          return a.order - b.order;
        });
        const text = normalizeStreamingText(parts.map((part) => part.text).join(""));
        const mappedRole = messageRoleMap.get(thread.id) ?? null;
        const role = mappedRole ?? inferRoleFromText(text);
        const rawAgent = messageAgentMap.get(thread.id) ?? null;
        const agentLabel =
          role === "assistant"
            ? formatAgentLabel(rawAgent)
            : role === "user"
            ? "You"
            : "Assistant";
        return { ...thread, role, text, agent: agentLabel, kind: "message" as const, done: Boolean(messageDoneMap.get(thread.id)) };
      })
      .sort((a, b) => {
        return a.firstSeq - b.firstSeq;
      });
  }, [messageDeltaEvents, messageRoleMap, messageDoneMap, messageAgentMap]);

  const auxItems = useMemo<MessageItem[]>(() => {
    const isAuxType = (type: string) =>
      type.startsWith("tool.execute.")
      || ["tool.execute", "tool.result", "file.edited", "command.executed"].includes(type);

    const findStringByKey = (value: unknown, keys: Set<string>, depth = 0): string | null => {
      if (depth > 6) return null;
      if (Array.isArray(value)) {
        for (const item of value) {
          const found = findStringByKey(item, keys, depth + 1);
          if (found) return found;
        }
        return null;
      }
      if (value && typeof value === "object") {
        const obj = value as Record<string, unknown>;
        for (const [key, entry] of Object.entries(obj)) {
          if (keys.has(key) && typeof entry === "string" && entry.trim()) {
            return entry.trim();
          }
        }
        for (const entry of Object.values(obj)) {
          const found = findStringByKey(entry, keys, depth + 1);
          if (found) return found;
        }
      }
      return null;
    };

    const formatAuxEvent = (event: OpencodeEvent) => {
      const parsed = tryParseJson(event.raw)?.value;
      const base =
        parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
      const payloadObj =
        base && base.payload && typeof base.payload === "object"
          ? (base.payload as Record<string, unknown>)
          : base;
      const toolName =
        findStringByKey(payloadObj, new Set(["tool", "tool_name", "toolName", "name"])) ?? null;
      const filePath =
        findStringByKey(payloadObj, new Set(["filePath", "file_path", "filepath", "path", "file"])) ?? null;
      const command =
        findStringByKey(payloadObj, new Set(["command", "cmd"])) ?? null;
      const label =
        event.type === "tool.execute.before" || event.type === "tool.execute"
          ? "Tool Exec"
          : event.type === "tool.execute.after" || event.type === "tool.result"
          ? "Tool Result"
          : event.type === "file.edited"
          ? "File Edited"
          : event.type === "command.executed"
          ? "Command Executed"
          : event.type;
      const titleValue = toolName ?? filePath ?? (label === "Command Executed" ? command : null);
      const title = titleValue ? `**${label}** \`${titleValue}\`` : `**${label}**`;
      const outputText =
        label === "Tool Result" || label === "Command Executed"
          ? findStringByKey(payloadObj, new Set(["output", "result", "stdout", "stderr"])) ?? null
          : null;
      const diffText =
        label === "File Edited"
          ? findStringByKey(payloadObj, new Set(["diff", "patch"])) ?? null
          : null;
      const details = outputText ?? diffText;
      const body = payloadObj ? JSON.stringify(payloadObj, null, 2) : event.raw;
      const detailBlock = details ? `\n\n\`\`\`text\n${details}\n\`\`\`` : "";
      return `${title}${detailBlock}\n\n\`\`\`json\n${body}\n\`\`\``;
    };

    return opencodeEvents
      .filter((event) => isAuxType(event.type))
      .sort((a, b) => {
        const aSeq = typeof a.seq === "number" ? a.seq : 0;
        const bSeq = typeof b.seq === "number" ? b.seq : 0;
        if (aSeq !== bSeq) return aSeq - bSeq;
        return 0;
      })
      .map((event) => {
        const seq = typeof event.seq === "number" ? event.seq : 0;
        const taskId = resolveEventTaskId(event);
        const parsed = tryParseJson(event.raw)?.value;
        const base =
          parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
        const payloadObj =
          base && base.payload && typeof base.payload === "object"
            ? (base.payload as Record<string, unknown>)
            : base;
        const rawAgent =
          findStringByKey(
            payloadObj,
            new Set(["agent", "agent_name", "agentName", "mode", "owner_agent", "ownerAgent"])
          ) ?? null;
        const agentLabel = formatAgentLabel(rawAgent);
        const kind =
          event.type === "file.edited"
            ? "file"
            : event.type === "command.executed"
            ? "command"
            : "tool";
        return {
          id: `aux:${event.id}`,
          role: "assistant" as const,
          text: formatAuxEvent(event),
          agent: agentLabel,
          kind,
          done: true,
          taskId,
          firstSeq: seq,
          updatedSeq: seq,
          firstAt: event.ts,
          updatedAt: event.ts,
          chunks: 1
        };
      });
  }, [opencodeEvents, sessionTaskMap]);

  const allItems = useMemo<MessageItem[]>(() => {
    return [...messageBlocks, ...auxItems].sort((a, b) => {
      return a.firstSeq - b.firstSeq;
    });
  }, [messageBlocks, auxItems]);

  const messageTaskCounts = useMemo(() => {
    const counts: Record<string, number> = { all: allItems.length };
    runningTaskIds.forEach((id) => {
      counts[id] = 0;
    });
    allItems.forEach((item) => {
      if (item.taskId && item.taskId in counts) {
        counts[item.taskId] += 1;
      }
    });
    return counts;
  }, [allItems, runningTaskIds]);

  const messageThreads = useMemo<MessageItem[]>(() => {
    if (messageTaskTab === "all") return allItems;
    return allItems.filter((item) => item.taskId === messageTaskTab);
  }, [allItems, messageTaskTab]);

  return {
    messageThreads,
    runningTasks,
    messageTaskTab,
    setMessageTaskTab,
    messageTaskCounts
  };
};
