"use client";

import React, { createContext, useContext, useEffect, useState, ReactNode } from "react";
import { apiClient, ApiError, UserProfile } from "@/services/apiClient";

interface AuthContextType {
  user: UserProfile | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<any>;
  verifyOTP: (userId: string, otpCode: string) => Promise<UserProfile>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);

  const initAuth = async () => {
    setIsLoading(true);
    try {
      if (typeof window !== "undefined") {
        // The session itself is an httpOnly cookie; the stored profile only says one may exist.
        // Tokens kept in localStorage by older versions are discarded.
        localStorage.removeItem("access_token");
        localStorage.removeItem("refresh_token");
        const stored = localStorage.getItem("user_profile");
        if (stored) {
          try {
            const profile = await apiClient.getMe();
            setUser(profile);
            localStorage.setItem("user_profile", JSON.stringify(profile));
          } catch (e) {
            if (e instanceof ApiError && (e.status === 401 || e.status === 403)) throw e;
            // Not a verdict on the session: the request was aborted (the page navigated away
            // while it ran), the network dropped, or the API answered 5xx. Signing out here
            // showed students the login page mid-exam with a valid session. Keep the stored
            // profile; the API still checks every request.
            try {
              setUser(JSON.parse(stored));
            } catch {
              setUser(null);
            }
          }
        }
      }
    } catch {
      apiClient.clearTokens();
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    initAuth();
  }, []);

  const login = async (email: string, password: string): Promise<any> => {
    setIsLoading(true);
    try {
      const response = await apiClient.login(email, password);
      if (response.requires_2fa) {
        return response;
      }
      setUser(response.user);
      return response;
    } finally {
      setIsLoading(false);
    }
  };

  const verifyOTP = async (userId: string, otpCode: string): Promise<UserProfile> => {
    setIsLoading(true);
    try {
      const response = await apiClient.verifyOTP(userId, otpCode);
      setUser(response.user);
      return response.user;
    } finally {
      setIsLoading(false);
    }
  };

  const logout = async () => {
    await apiClient.logout();
    setUser(null);
    if (typeof window !== "undefined") {
      window.location.href = "/auth/login";
    }
  };

  const refreshUser = async () => {
    try {
      const profile = await apiClient.getMe();
      setUser(profile);
    } catch {
      await logout();
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: !!user,
        isLoading,
        login,
        verifyOTP,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
