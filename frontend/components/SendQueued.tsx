import { useEffect } from 'react';
import { AppState } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useIsOffline } from '../hooks/useIsOffline';
import { sendQueued } from '../lib/recorder/sendQueued';
import { getStore } from '../lib/recorder/task';

/** How often to try again while a hike is waiting and the app is on screen. */
const RETRY_MS = 15_000;

/** Adds the hikes that were finished without a connection, once Cairn can be reached. */
export function SendQueued() {
  const { user, api } = useAuth();
  const isOffline = useIsOffline();

  useEffect(() => {
    if (!user) return;
    const trySending = () => {
      if (AppState.currentState !== 'active') return;
      try {
        // Nothing waiting: no request is made
        if (getStore().queued(user.id).length) sendQueued(user.id, api).catch((e) => console.error('Could not send hikes:', e));
      } catch (e) {
        console.error('Could not read recordings:', e);
      }
    };
    trySending();
    const timer = setInterval(trySending, RETRY_MS);
    const subscription = AppState.addEventListener('change', trySending);
    return () => {
      clearInterval(timer);
      subscription.remove();
    };
  }, [user?.id, api, isOffline]);

  return null;
}
