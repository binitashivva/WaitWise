import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { queryClient, SESSION_EXPIRED_EVENT } from "../api/queryClient";
import { ApiError, setCsrfToken, UnknownResultError } from "../api/client";
import * as api from "../api/endpoints";
import type { Identity } from "../api/types";
import { useHeartbeat } from "../hooks/useHeartbeat";

interface AuthState {
  identity: Identity | null;
  loading: boolean;
  today: string | null;
  expired: boolean;
  /** The server never confirmed a sign-out (a dropped connection): the person is still signed
   * in as far as anyone can tell, so patient data must stay hidden until logout() succeeds. */
  signOutFailed: boolean;
  /** The server answered a sign-out with a refusal: its message. The person is still signed in. */
  signOutRefused: string | null;
  setToday: (today: string) => void;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [today, setTodayState] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [expired, setExpired] = useState(false);
  const [signOutFailed, setSignOutFailed] = useState(false);
  const [signOutRefused, setSignOutRefused] = useState<string | null>(null);

  const adopt = useCallback((next: Identity | null) => {
    setCsrfToken(next?.csrf_token ?? null);
    setIdentity(next);
    setTodayState(next?.today ?? null);
  }, []);

  useEffect(() => {
    function onExpired() {
      setExpired(true);
      setSignOutFailed(false);
      setSignOutRefused(null);
      queryClient.clear();
      adopt(null);
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, [adopt]);

  useEffect(() => {
    let cancelled = false;
    api
      .me(false)
      .then((next) => {
        if (!cancelled) adopt(next);
      })
      .catch(() => {
        if (!cancelled) adopt(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [adopt]);

  const login = useCallback(
    async (username: string, password: string) => {
      const next = await api.login(username, password);
      queryClient.clear(); // never keep another user's cached screen data
      setExpired(false);
      setSignOutFailed(false);
      setSignOutRefused(null);
      adopt(next);
    },
    [adopt],
  );

  const logout = useCallback(async () => {
    setSignOutRefused(null);
    try {
      await api.logout();
    } catch (error) {
      // 401: the session has already ended, so this is a sign-out. Otherwise the person is
      // still signed in as far as anyone can tell; only an unknown result gets the notice.
      if (!(error instanceof ApiError && error.status === 401)) {
        if (error instanceof UnknownResultError) setSignOutFailed(true);
        else if (error instanceof ApiError) setSignOutRefused(error.message);
        return;
      }
    }
    setSignOutFailed(false);
    queryClient.clear();
    setExpired(false);
    adopt(null);
  }, [adopt]);

  useHeartbeat(identity !== null);

  return (
    <AuthContext.Provider
      value={{
        identity,
        loading,
        today,
        expired,
        signOutFailed,
        signOutRefused,
        setToday: setTodayState,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
