/** Who is signed in, kept between starts of the app. */

import { ApiError, apiRequest, canReachCairn, timing } from './api';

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

export function createSession<User extends { token?: string }>({ storage, show, toUser }: Options<User>) {
  const signIn = (user: User) => {
    show(user);
    storage.set(SESSION_KEY, JSON.stringify(user)).catch((e) => console.error('Failed to save session:', e));
  };

  const signOut = () => {
    show(null);
    storage.remove(SESSION_KEY).catch((e) => console.error('Failed to clear session:', e));
  };

  /**
   * Restores the saved session, so a reload or app restart doesn't sign the user out. Resolves as soon
   * as the app can be shown, which is before a slow server has answered.
   */
  const restore = async () => {
    try {
      // First, so that without a connection the app opens right away
      const isThere = await canReachCairn();
      const saved: User | null = JSON.parse((await storage.get(SESSION_KEY)) ?? 'null');
      if (!saved?.token) return;
      const { token } = saved;
      // No signal or a failing server says nothing about the session: keep it and let screens offer a retry
      const checked = apiRequest('/users/me', { token })
        .then((profile) => signIn(toUser(profile, token)))
        .catch((e) => (isSessionGone(e) ? signOut() : show(saved)));
      await new Promise<void>((done) => {
        // Waited for only briefly. The request goes on, and its answer is used when it comes
        const timer = setTimeout(
          () => {
            show(saved);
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

  return { signIn, signOut, restore };
}
