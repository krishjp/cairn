import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { ApiError, ApiOptions } from '../lib/api';
import { gotFresh, isUnreachable, keptName, showedKept } from '../lib/keptAnswers';
import { forgetHandoffs } from '../lib/handoff';
import { clearCached, readCached, writeCached } from '../lib/pageCache';
import { createSession } from '../lib/session';
import { storage } from '../lib/storage';

interface User {
  id: string;
  name: string;
  username: string;
  isAdmin: boolean;
  isPrivate: boolean;
  email: string | null;
  /** Such as "email" and "google". Missing in a session saved by an older version. */
  signInMethods?: string[];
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
    signInMethods: profile.sign_in_methods,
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
        if (!next) {
          clearCached();
          forgetHandoffs();
        }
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

  // Reads are kept on the phone, and the last one stands in while Ometto can't be reached
  const api = useCallback(
    async <T,>(path: string, options?: Omit<ApiOptions, 'token'>): Promise<T> => {
      const name = keptName(path, options);
      try {
        const data = await session.request<T>(token, path, options);
        // Not after signing out, which has just cleared what was kept
        if (name && session.isCurrent(token)) {
          gotFresh();
          writeCached(name, user?.id, data);
        }
        return data;
      } catch (e) {
        const kept = name && e instanceof ApiError && isUnreachable(e.status) ? readCached<T>(name, user?.id) : null;
        if (kept === null) throw e;
        showedKept();
        return kept;
      }
    },
    [session, token, user?.id]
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
