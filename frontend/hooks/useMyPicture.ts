import { useCallback, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { useArrived, useUploads } from '../lib/photoQueue';

/** The signed-in hiker's picture: the one on its way if there is one, else the server's. */
export function useMyPicture() {
  const { api, user } = useAuth();
  const waiting = useUploads(user?.id).find((each) => !each.activityId);
  const arrived = useArrived();
  const [kept, setKept] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  useFocusEffect(
    useCallback(() => {
      api<{ avatar?: string | null }>('/users/me')
        .then((me) => setKept(me.avatar ?? null))
        .catch(() => {});
    }, [api, arrived, version])
  );
  return {
    picture: waiting && !waiting.error ? waiting.uri : kept,
    waiting,
    reload: () => setVersion((n) => n + 1),
  };
}
