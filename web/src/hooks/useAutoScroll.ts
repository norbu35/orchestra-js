import type { RefObject } from "react";
import { useEffect } from "react";

export const useAutoScroll = (
  ref: RefObject<HTMLElement | null>,
  deps: unknown[],
  enabled: boolean,
  direction: "top" | "bottom" = "bottom"
) => {
  // Effect 1: Force scroll when enabled becomes true (or on mount if true)
  useEffect(() => {
    if (!enabled) return;
    const node = ref.current;
    if (!node) return;

    if (direction === "bottom") {
      node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
    } else {
      node.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, [enabled, direction, ref]);

  // Effect 2: Sticky scroll on content updates
  useEffect(() => {
    if (!enabled) return;
    const node = ref.current;
    if (!node) return;

    const threshold = 100;
    
    if (direction === "bottom") {
      const isNearBottom = node.scrollHeight - node.scrollTop - node.clientHeight < threshold;
      if (isNearBottom) {
        node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
      }
    } else {
      const isNearTop = node.scrollTop < threshold;
      if (isNearTop) {
        node.scrollTo({ top: 0, behavior: "smooth" });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
};