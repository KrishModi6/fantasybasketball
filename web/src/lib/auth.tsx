import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, getToken, isLocalApp, setToken } from "./api";
import type { User } from "./types";

interface AuthState {
  user: User | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  signOut: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(Boolean(getToken()) || isLocalApp());
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const qc = useQueryClient();
  const localSignInFlight = useRef<Promise<void> | null>(null);
  const authEpoch = useRef(0);

  const localSignIn = useCallback(() => {
    if (!localSignInFlight.current) localSignInFlight.current = (async () => {
      const r = await api<{ token: string; user: User }>("/api/auth/local", { method: "POST" });
      setToken(r.token);
      setUser(r.user);
    })().finally(() => { localSignInFlight.current = null; });
    return localSignInFlight.current;
  }, []);

  useEffect(() => {
    const epoch = authEpoch.current;
    if (!getToken()) {
      if (isLocalApp()) localSignIn().catch(() => setRestoreError("Could not restore your session. Check your connection and retry.")).finally(() => setLoading(false));
      return;
    }
    api<User>("/api/auth/me")
      .then((user) => { if (authEpoch.current === epoch) setUser(user); })
      .catch((err: unknown) => {
        if (authEpoch.current !== epoch) return;
        if (!(err instanceof ApiError && err.status === 401)) throw err;
        return isLocalApp() ? localSignIn() : undefined;
      })
      .catch(() => { if (authEpoch.current === epoch) setRestoreError("Could not restore your session. Check your connection and retry."); })
      .finally(() => { if (authEpoch.current === epoch) setLoading(false); });
  }, [localSignIn, restoreAttempt]);

  useEffect(() => {
    const onOut = () => {
      authEpoch.current += 1;
      setRestoreError(null);
      setUser(null);
      qc.clear();
      if (isLocalApp()) { setLoading(true); void localSignIn().catch(() => setRestoreError("Could not restore your session. Check your connection and retry.")).finally(() => setLoading(false)); } else setLoading(false);
    };
    window.addEventListener("cs:signed-out", onOut);
    return () => window.removeEventListener("cs:signed-out", onOut);
  }, [qc, localSignIn]);

  const signIn = useCallback(async (email: string, password: string) => {
    const r = await api<{ token: string; user: User }>("/api/auth/login", { body: { email, password } });
    setToken(r.token);
    setUser(r.user);
  }, []);

  const register = useCallback(async (email: string, password: string, display_name: string) => {
    const r = await api<{ token: string; user: User }>("/api/auth/register", { body: { email, password, display_name } });
    setToken(r.token);
    setUser(r.user);
  }, []);

  const signOut = useCallback(() => {
    setToken(null);
    setUser(null);
    qc.clear();
  }, [qc]);

  const value = useMemo(() => ({ user, loading, signIn, register, signOut }), [user, loading, signIn, register, signOut]);
  return <Ctx.Provider value={value}>{restoreError ? <div className="content"><p role="alert">{restoreError}</p><button type="button" className="btn" onClick={() => { setRestoreError(null); setLoading(true); setRestoreAttempt((n) => n + 1); }}>Retry</button>{!isLocalApp() && <button type="button" className="btn" onClick={() => { setToken(null); setRestoreError(null); }}>Sign in instead</button>}</div> : children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
