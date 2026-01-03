import type { RefObject } from "react";
import { useEffect } from "react";

export const useAutoScroll = (
  ref: RefObject<HTMLElement | null>,
  deps: unknown[],
  enabled: boolean,
  direction: "top" | "bottom" = "bottom"
) => {
  useEffect(() => {
    if (!enabled) return;
    const node = ref.current;
    if (!node) return;
    
    const threshold = 100;
    const isNearBottom = node.scrollHeight - node.scrollTop - node.clientHeight < threshold;
    const isNearTop = node.scrollTop < threshold;

    if (direction === "bottom" && isNearBottom) {
      node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
    }

    if (direction === "top" && isNearTop) {
      node.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, [enabled, ref, ...deps]);
};
