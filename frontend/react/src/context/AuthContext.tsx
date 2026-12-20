import React, { createContext, useContext, useEffect, useMemo, useState } from "react";
import {
  AuthUser,
  clearSessionState,
  fetchMe,
  loginRequest,
  logoutRequest,
  refreshCsrfToken,
} from "../utils/auth";

type AuthContextValue = {
  user: AuthUser | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  hasPermission: (permission: string) => boolean;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    clearSessionState();
    fetchMe()
      .then(async (me) => {
        await refreshCsrfToken();
        setUser(me);
      })
      .catch(() => {
        clearSessionState();
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (username: string, password: string) => {
    setLoading(true);
    try {
      await loginRequest(username, password);
      const me = await fetchMe();
      setUser(me);
    } catch (err) {
      clearSessionState();
      setUser(null);
      throw err;
    } finally {
      setLoading(false);
    }
  };

  const logout = async () => {
    await logoutRequest();
    setUser(null);
  };

  const hasPermission = (permission: string) => {
    if (!user) return false;
    return (user.permissions || []).includes(permission);
  };

  const value = useMemo(
    () => ({ user, loading, login, logout, hasPermission }),
    [user, loading]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth deve ser usado dentro de AuthProvider");
  }
  return ctx;
};
