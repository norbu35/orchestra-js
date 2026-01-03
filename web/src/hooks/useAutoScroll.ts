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
    
    const threshold = 100;
    const isNearBottom = node.scrollHeight - node.scrollTop - node.clientHeight < threshold;
    
    if (isNearBottom) {
      node.scrollTo({
        top: node.scrollHeight,
        behavior: 'smooth'
      });
    }
  }, [enabled, ref, ...deps]);
};
