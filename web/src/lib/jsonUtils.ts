export const tryParseJson = (raw: string) => {
  const safeParse = (value: string) => {
    try {
      return JSON.parse(value);
    } catch {
      return null;
    }
  };

  const unwrapStringJson = (value: unknown) => {
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
        const nested = safeParse(trimmed);
        if (nested !== null) return nested;
      }
    }
    return value;
  };

  const direct = safeParse(raw);
  if (direct !== null) {
    return { value: unwrapStringJson(direct), prefix: "", suffix: "" };
  }

  const trimmed = raw.trim();
  const startIdx = trimmed.search(/[\[{]/);
  if (startIdx >= 0) {
    const prefix = trimmed.slice(0, startIdx).trim();
    const candidate = trimmed.slice(startIdx);
    let parsed = safeParse(candidate);
    let suffix = "";
    if (parsed === null) {
      const lastBrace = Math.max(candidate.lastIndexOf("}"), candidate.lastIndexOf("]"));
      if (lastBrace > 0) {
        const slice = candidate.slice(0, lastBrace + 1);
        parsed = safeParse(slice);
        suffix = candidate.slice(lastBrace + 1).trim();
      }
    }
    if (parsed !== null) {
      return { value: unwrapStringJson(parsed), prefix, suffix };
    }
  }

  return null;
};

export const extractSummary = (message: string) => {
  const parsed = (() => {
    try {
      return JSON.parse(message);
    } catch {
      return null;
    }
  })();
  if (parsed && typeof parsed === "object") {
    const asAny = parsed as Record<string, unknown>;
    const latest = asAny.latest_message as { text?: string } | undefined;
    if (latest?.text && typeof latest.text === "string") {
      return latest.text.trim();
    }
    const error = asAny.error;
    if (typeof error === "string" && error.trim()) {
      return error.trim();
    }
    const messageValue = asAny.message;
    if (typeof messageValue === "string" && messageValue.trim()) {
      return messageValue.trim();
    }
  }
  return message.trim();
};
