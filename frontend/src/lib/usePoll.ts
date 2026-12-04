import { useCallback, useEffect, useRef, useState } from "react";

/** Minimal polling query: refetches every `intervalMs` while the tab is visible. */
export function usePoll<T>(fetcher: (() => Promise<T>) | null, intervalMs = 3000) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<Error | null>(null);
  const ref = useRef(fetcher);
  ref.current = fetcher;

  const refresh = useCallback(async () => {
    const f = ref.current;
    if (!f) return;
    try {
      setData(await f());
      setError(null);
    } catch (e) {
      setError(e as Error);
    }
  }, []);

  const enabled = fetcher !== null;
  useEffect(() => {
    if (!enabled) return;
    refresh();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [enabled, intervalMs, refresh]);

  return { data, error, refresh };
}
