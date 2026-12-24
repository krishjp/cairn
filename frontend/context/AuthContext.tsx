import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { ApiError, ApiOptions, apiRequest } from '../lib/api';
import { storage } from '../lib/storage';

const SESSION_KEY = 'cairn.session';

interface User {
  id: string;
  name: string;
  username: string;
  isAdmin: boolean;
  isPrivate: boolean;
  email: string | null;
  stravaLinked: boolean;
  token?: string;
}

interface AuthContextType {
  user: User | null;
  isLoading: boolean;
  signIn: (userData: User) => void;
  signOut: () => void;
  token: string | null;
  /** Authenticated API call. Signs the user out if their session has expired. */
  api: <T = any>(path: string, options?: Omit<ApiOptions, 'token'>) => Promise<T>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

/** Maps the backend's user payload to the app's session user. */
export function toSessionUser(profile: any, token: string): User {
  return {
    id: profile.id,
    name: profile.display_name || 'Explorer',
    username: profile.username,
    isAdmin: profile.is_admin,
    isPrivate: profile.is_private,
    email: profile.email,
    stravaLinked: profile.strava_linked,
    token,
  };
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const token = user?.token ?? null;

  const signIn = useCallback((userData: User) => {
    setUser(userData);
    storage.set(SESSION_KEY, JSON.stringify(userData)).catch((e) => console.error('Failed to save session:', e));
  }, []);

  const signOut = useCallback(() => {
    setUser(null);
    storage.remove(SESSION_KEY).catch((e) => console.error('Failed to clear session:', e));
  }, []);

  // Restore the previous session, so a reload or app restart doesn't sign the user out.
  useEffect(() => {
    const restore = async () => {
      let saved: User | null = null;
      try {
        saved = JSON.parse((await storage.get(SESSION_KEY)) ?? 'null');
        if (saved?.token) {
          signIn(toSessionUser(await apiRequest('/users/me', { token: saved.token }), saved.token));
        }
      } catch (e) {
        if (saved?.token && !(e instanceof ApiError)) {
          setUser(saved); // Offline: keep the session and let screens show their own errors.
        } else {
          signOut();
        }
      } finally {
        setIsLoading(false);
      }
    };
    restore();
  }, [signIn, signOut]);

  const api = useCallback(
    async <T,>(path: string, options: Omit<ApiOptions, 'token'> = {}): Promise<T> => {
      try {
        return await apiRequest<T>(path, { ...options, token });
      } catch (e) {
        if (e instanceof ApiError && e.isSessionExpired) signOut();
        throw e;
      }
    },
    [token, signOut]
  );

  return (
    <AuthContext.Provider value={{ user, token, isLoading, signIn, signOut, api }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
