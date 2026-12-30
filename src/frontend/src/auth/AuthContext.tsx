import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { queryClient, SESSION_EXPIRED_EVENT } from "../api/queryClient";
import { setCsrfToken } from "../api/client";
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

  const adopt = useCallback((next: Identity | null) => {
    setCsrfToken(next?.csrf_token ?? null);
    setIdentity(next);
    setTodayState(next?.today ?? null);
  }, []);

  useEffect(() => {
    function onExpired() {
      setExpired(true);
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
      adopt(next);
    },
    [adopt],
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // Not confirmed: never show the login page as if it had worked -- the session may
      // still be live server-side. The caller keeps offering to try again.
      setSignOutFailed(true);
      return;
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
