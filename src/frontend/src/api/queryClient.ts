import { QueryCache, QueryClient } from "@tanstack/react-query";
import { ApiError } from "./client";

export const SESSION_EXPIRED_EVENT = "waitwise:session-expired";

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) {
        window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
      }
    },
  }),
  defaultOptions: {
    queries: {
      retry: false, // ApiError/UnknownResultError are handled explicitly, not by blind retries
      refetchOnWindowFocus: true,
      refetchOnReconnect: true,
    },
  },
});
