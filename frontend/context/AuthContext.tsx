import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { ApiOptions } from '../lib/api';
import { clearCached } from '../lib/pageCache';
import { createSession } from '../lib/session';
import { storage } from '../lib/storage';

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
  /** Does nothing if this session has been replaced since the screen read it, so a late answer can't. */
  signOut: () => void;
  /** Takes the signed-in hiker's changed profile, unless their session is over by then. */
  updateUser: (profile: any) => void;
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
  const [session] = useState(() =>
    createSession<User>({
      storage,
      show: (next) => {
        // Signed out: what was kept of their pages goes too
        if (!next) clearCached();
        setUser(next);
      },
      toUser: toSessionUser,
    })
  );
  const { signIn } = session;
  // These are for the session on screen now, and do nothing once it has been replaced
  const signOut = useCallback(() => session.signOutOf(token), [session, token]);
  const updateUser = useCallback((profile: any) => session.update(token, profile), [session, token]);

  // The app shows nothing until the saved session is read
  useEffect(() => {
    session.restore().finally(() => setIsLoading(false));
  }, [session]);

  const api = useCallback(
    <T,>(path: string, options?: Omit<ApiOptions, 'token'>): Promise<T> => session.request<T>(token, path, options),
    [session, token]
  );

  return (
    <AuthContext.Provider value={{ user, token, isLoading, signIn, signOut, updateUser, api }}>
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
