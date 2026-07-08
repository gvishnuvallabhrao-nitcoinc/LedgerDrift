import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { clearToken, getToken, login as apiLogin, setToken as persistToken, signup as apiSignup } from "../api/client";

interface AuthContextValue {
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (orgName: string, email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [isAuthenticated, setIsAuthenticated] = useState(() => Boolean(getToken()));

  const value = useMemo<AuthContextValue>(
    () => ({
      isAuthenticated,
      login: async (email, password) => {
        const token = await apiLogin(email, password);
        persistToken(token);
        setIsAuthenticated(true);
      },
      signup: async (orgName, email, password) => {
        const token = await apiSignup(orgName, email, password);
        persistToken(token);
        setIsAuthenticated(true);
      },
      logout: () => {
        clearToken();
        setIsAuthenticated(false);
      },
    }),
    [isAuthenticated]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
