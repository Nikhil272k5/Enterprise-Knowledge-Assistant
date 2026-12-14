import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { get, hasTokens, post, setAuthLostHandler, setTokens } from "./api";
import type { Tokens, User } from "./types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (p: { email: string; password: string; full_name: string; organization_name: string }) => Promise<void>;
  logout: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(hasTokens());

  const logout = useCallback(() => {
    setTokens(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setAuthLostHandler(logout);
    if (!hasTokens()) return;
    get<User>("/auth/me")
      .then(setUser)
      .catch(logout)
      .finally(() => setLoading(false));
  }, [logout]);

  const finish = useCallback(async (t: Tokens) => {
    setTokens(t);
    setUser(await get<User>("/auth/me"));
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      logout,
      login: async (email, password) => finish(await post<Tokens>("/auth/login", { email, password })),
      register: async (p) => finish(await post<Tokens>("/auth/register", p)),
    }),
    [user, loading, logout, finish],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside AuthProvider");
  return v;
}