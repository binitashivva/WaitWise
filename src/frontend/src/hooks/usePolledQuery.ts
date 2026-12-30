import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useCallback, useRef } from "react";

const POLL_INTERVAL_MS = 15_000;

/**
 * A query that polls automatically (and refetches on window focus / reconnect), always tagging
 * those fetches as automatic (the idle timeout ignores them). `refetchNow()` instead marks the
 * next fetch as a real, user-caused one -- for example right after an action succeeds.
 */
export function usePolledQuery<T>(
  key: readonly unknown[],
  fetcher: (auto: boolean) => Promise<T>,
  options: { enabled?: boolean } = {},
): UseQueryResult<T> & { refetchNow: () => void } {
  const nextIsAuto = useRef(true);

  const result = useQuery({
    queryKey: key,
    queryFn: () => {
      const auto = nextIsAuto.current;
      nextIsAuto.current = true; // back to the default for the one after this
      return fetcher(auto);
    },
    refetchInterval: POLL_INTERVAL_MS,
    enabled: options.enabled ?? true,
  });

  const refetchNow = useCallback(() => {
    nextIsAuto.current = false;
    void result.refetch();
  }, [result]);

  return Object.assign(result, { refetchNow });
}
