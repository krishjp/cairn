import { useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import { confirm, notify } from '../lib/dialogs';

/**
 * Takes a hike out of the hiker's hikes, once they confirm. The server hides it rather than
 * erasing it, so that it can be brought back from Settings.
 */
export function useDeleteHike(onDeleted: () => void) {
  const { api } = useAuth();
  // State updates too late to stop a fast double tap from asking twice
  const isAsking = useRef(false);

  return async (activityId: string) => {
    if (isAsking.current) return;
    isAsking.current = true;
    try {
      const isSure = await confirm(
        'Delete this hike?',
        "It leaves your hikes, with its review and photos. Your score of the trail comes from your other reviews of it; with none, the trail is no longer ranked. A recording of several trails leaves them all. You can bring it back from Settings, under hidden activities.",
        'Delete'
      );
      if (!isSure) return;
      await api('/strava/ignore', { method: 'POST', query: { activity_id: activityId } });
      onDeleted();
    } catch (e: any) {
      notify("Couldn't delete that", e.message);
    } finally {
      isAsking.current = false;
    }
  };
}
