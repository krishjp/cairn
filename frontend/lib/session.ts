/** Who is signed in, kept between starts of the app. */

import { ApiError, type ApiOptions, apiRequest, canReachServer, timing } from './api';

const SESSION_KEY = 'cairn.session';

export interface SessionStore {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
}

interface Options<User> {
  storage: SessionStore;
  /** Shows the app as this person, or signed out. */
  show: (user: User | null) => void;
  /** Maps the backend's user payload to the app's session user. */
  toUser: (profile: any, token: string) => User;
}

/** True when `/users/me` says the saved session is no good: expired, revoked or its account deleted. */
const isSessionGone = (e: unknown) =>
  e instanceof ApiError && (e.isSessionExpired || (e.status === 404 && e.message === 'User not found'));

/**
 * Answers can come long after they were asked for, when someone else may be signed in, or nobody.
 * So everything that follows from an answer names the session it was asked with.
 */
export function createSession<User extends { token?: string }>({ storage, show, toUser }: Options<User>) {
  let current: string | null = null;
  /** Counts every sign in and sign out. */
  let changes = 0;

  const signIn = (user: User) => {
    changes++;
    current = user.token ?? null;
    show(user);
    storage.set(SESSION_KEY, JSON.stringify(user)).catch((e) => console.error('Failed to save session:', e));
  };

  const signOut = () => {
    changes++;
    current = null;
    show(null);
    storage.remove(SESSION_KEY).catch((e) => console.error('Failed to clear session:', e));
  };

  /** Signs out, unless the session this is about has been replaced since. */
  const signOutOf = (token: string | null) => {
    if (token === current) signOut();
  };

  /** Takes a changed profile, unless its session is over: that would sign its hiker in again. */
  const update = (token: string | null, profile: unknown) => {
    if (token && token === current) signIn(toUser(profile, token));
  };

  /** Whether this is still the session on screen. */
  const isCurrent = (token: string | null) => token === current;

  /** An API call for one session. Signs it out if it has expired. */
  const request = async <T,>(token: string | null, path: string, options: Omit<ApiOptions, 'token'> = {}): Promise<T> => {
    try {
      return await apiRequest<T>(path, { ...options, token });
    } catch (e) {
      if (e instanceof ApiError && e.isSessionExpired) signOutOf(token);
      throw e;
    }
  };

  /**
   * Restores the saved session, so a reload or app restart doesn't sign the user out. Resolves as soon
   * as the app can be shown, which is before a slow server has answered.
   */
  const restore = async () => {
    const before = changes;
    // Signing in or out meanwhile says more than what was saved, or what the server says about that
    const isStillWanted = () => changes === before;
    try {
      // First, so that without a connection the app opens right away
      const isThere = await canReachServer();
      const saved: User | null = JSON.parse((await storage.get(SESSION_KEY)) ?? 'null');
      if (!saved?.token || !isStillWanted()) return;
      const { token } = saved;
      const showSaved = () => {
        if (!isStillWanted()) return;
        current = token;
        show(saved);
      };
      // No signal or a failing server says nothing about the session: keep it and let screens offer a retry
      const checked = apiRequest('/users/me', { token })
        .then((profile) => {
          if (isStillWanted()) signIn(toUser(profile, token));
        })
        .catch((e) => {
          if (!isSessionGone(e)) showSaved();
          else if (isStillWanted()) signOut();
        });
      await new Promise<void>((done) => {
        // Waited for only briefly. The request goes on, and its answer is used when it comes
        const timer = setTimeout(
          () => {
            showSaved();
            done();
          },
          isThere ? timing.checkMs : 0
        );
        checked.finally(() => {
          clearTimeout(timer);
          done();
        });
      });
    } catch (e) {
      console.error('Failed to restore session:', e);
    }
  };

  return { signIn, signOutOf, isCurrent, update, request, restore };
}
