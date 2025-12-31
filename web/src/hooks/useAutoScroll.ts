import type { RefObject } from "react";
import { useEffect } from "react";

export const useAutoScroll = (
  ref: RefObject<HTMLElement | null>,
  deps: unknown[],
  enabled: boolean
) => {
  useEffect(() => {
    if (!enabled) return;
    const node = ref.current;
    if (!node) return;
    requestAnimationFrame(() => {
      node.scrollTop = node.scrollHeight;
    });
  }, [enabled, ref, ...deps]);
};
