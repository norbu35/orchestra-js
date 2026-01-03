import { useMemo } from "react";
import { formatDuration } from "../lib/format";
import { tryParseJson } from "../lib/jsonUtils";
import type { Log } from "../lib/types";

export function usePlanRepairLogic(logs: Log[]) {
  const planRepairNotice = useMemo(() => {
    const formatTasks = (value: unknown) => {
      if (Array.isArray(value)) {
        return value.filter((entry) => typeof entry === "string").join(", ") || null;
      }
      return null;
    };
    const toNum = (value: unknown) => {
      const num = typeof value === "number" ? value : Number(value);
      return Number.isFinite(num) ? num : null;
    };
    const buildExhaustedNotice = (parsed: Record<string, unknown>, suffix: string) => {
      const maxAttempts = typeof parsed.max_attempts === "number" ? parsed.max_attempts : undefined;
      const finalErrorCount =
        typeof parsed.final_error_count === "number" ? parsed.final_error_count : undefined;
      const sampleErrors = Array.isArray(parsed.errors_sample)
        ? (parsed.errors_sample as unknown[]).filter((entry) => typeof entry === "string").slice(0, 3)
        : [];
      const sample = sampleErrors.length ? ` Example: ${sampleErrors.join(" · ")}` : "";
      return {
        message: `Plan repair exhausted after ${maxAttempts ?? "?"} attempt(s)${finalErrorCount ? ` (${finalErrorCount} remaining issue${finalErrorCount === 1 ? "" : "s"})` : ""}.${suffix}${sample}`,
        variant: "error"
      } as const;
    };

    const latestRelevant = logs.find((log) => {
      const parsed = tryParseJson(log.message)?.value;
      if (!parsed || typeof parsed !== "object") return false;
      const event = typeof (parsed as any).event === "string" ? (parsed as any).event : "";
      return event.startsWith("plan.repair") || event.startsWith("plan.load");
    });
    if (!latestRelevant) return null;

    const parsedResult = tryParseJson(latestRelevant.message)?.value;
    if (!parsedResult || typeof parsedResult !== "object") return null;
    const parsed = parsedResult as Record<string, unknown>;
    const event = typeof parsed.event === "string" ? parsed.event : "";

    const attempt = typeof parsed.attempt === "number" ? parsed.attempt : undefined;
    const maxAttempts = typeof parsed.max_attempts === "number" ? parsed.max_attempts : undefined;
    const reason = typeof parsed.reason === "string" ? parsed.reason : undefined;
    const errorCount = typeof parsed.error_count === "number" ? parsed.error_count : undefined;
    const durationMs = typeof parsed.duration_ms === "number" ? parsed.duration_ms : undefined;
    const model = typeof parsed.model === "string" ? parsed.model : undefined;
    const taskList = formatTasks(parsed.task_ids);

    if (event === "plan.load.failed") {
      const latestRepairExhausted = logs.find((log) => {
        const parsed = tryParseJson(log.message)?.value;
        return Boolean(parsed && typeof parsed === "object" && (parsed as any).event === "plan.repair.exhausted");
      });
      const loadFailedId = toNum(latestRelevant.id);
      const exhaustedId = latestRepairExhausted ? toNum(latestRepairExhausted.id) : null;
      const sameRun =
        loadFailedId !== null
        && exhaustedId !== null
        && loadFailedId >= exhaustedId
        && loadFailedId - exhaustedId <= 10;
      if (latestRepairExhausted && sameRun) {
        const exhaustedParsed = tryParseJson(latestRepairExhausted.message)?.value;
        if (exhaustedParsed && typeof exhaustedParsed === "object") {
          return buildExhaustedNotice(exhaustedParsed as Record<string, unknown>, " Plan load failed.");
        }
      }
      return {
        message: `Plan load failed${reason ? `: ${reason}` : ""}.`,
        variant: "error"
      };
    }

    if (event === "plan.load.succeeded") {
      const taskCount = typeof parsed.task_count === "number" ? parsed.task_count : undefined;
      return {
        message: `Plan loaded successfully${taskCount ? ` (${taskCount} tasks)` : ""}.`,
        variant: "info"
      };
    }

    switch (event) {
        case "plan.repair.started":
          return {
            message: `Plan repair started${errorCount ? ` (${errorCount} issue${errorCount === 1 ? "" : "s"})` : ""}.`,
            variant: "info"
          };
        case "plan.repair.llm.request.started":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} sent to Strategist${model ? ` (${model})` : ""}${taskList ? ` targeting ${taskList}` : ""}. Waiting for response…`,
            variant: "info"
          };
        case "plan.repair.llm.response.received":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} received response${durationMs ? ` in ${formatDuration(durationMs)}` : ""}. Validating…`,
            variant: "info"
          };
        case "plan.repair.targeting":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} targeting ${taskList || "the plan"}…`,
            variant: "info"
          };
        case "plan.repair.validation_failed":
          return {
            message:
              attempt && maxAttempts && attempt >= maxAttempts
                ? `Plan repair attempt ${attempt}/${maxAttempts} produced an invalid plan. No attempts remain.`
                : `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} produced an invalid plan${errorCount ? ` (${errorCount} issues)` : ""} and will retry.`,
            variant: "warning"
          };
        case "plan.repair.failed":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} failed${reason ? `: ${reason}` : ""}.`,
            variant: "warning"
          };
        case "plan.repair.succeeded":
          return {
            message: `Plan repair succeeded on attempt ${attempt ?? "?"}/${maxAttempts ?? "?"}.`,
            variant: "info"
          };
        case "plan.repair.no_text":
        case "plan.repair.no_yaml":
        case "plan.repair.invalid_yaml":
          return {
            message: `Plan repair attempt ${attempt ?? "?"}/${maxAttempts ?? "?"} could not parse the response and will retry.`,
            variant: "warning"
          };
        case "plan.repair.exhausted":
          return buildExhaustedNotice(parsed, "");
        default:
          return null;
    }
  }, [logs]);

  return { planRepairNotice };
}
