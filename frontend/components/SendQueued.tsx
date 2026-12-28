import { useEffect } from 'react';
import { AppState } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useIsOffline } from '../hooks/useIsOffline';
import { sendQueued } from '../lib/recorder/sendQueued';
import { sendReviews, useReviews } from '../lib/reviewQueue';
import { getStore } from '../lib/recorder/task';

/** How often to try again while a hike is waiting and the app is on screen. */
const RETRY_MS = 15_000;

/** Sends the hikes and reviews saved without a connection, once Ometto can be reached. */
export function SendQueued() {
  const { user, api } = useAuth();
  const isOffline = useIsOffline();
  const reviews = useReviews();

  useEffect(() => {
    if (!user) return;
    const trySending = () => {
      if (AppState.currentState !== 'active') return;
      // Nothing waiting: no request is made. Hikes go first, for their reviews to have one
      const hikes = async () => {
        if (getStore().queued(user.id).length) await sendQueued(user.id, api);
      };
      hikes()
        .catch((e) => console.error('Could not send hikes:', e))
        .then(() => sendReviews(user.id, api))
        .catch((e) => console.error('Could not send reviews:', e));
    };
    trySending();
    const timer = setInterval(trySending, RETRY_MS);
    const subscription = AppState.addEventListener('change', trySending);
    return () => {
      clearInterval(timer);
      subscription.remove();
    };
  }, [user?.id, api, isOffline, reviews.length]);

  return null;
}
