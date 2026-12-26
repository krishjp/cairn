import { useEffect } from 'react';
import { AppState } from 'react-native';
import { useIsOffline } from '../hooks/useIsOffline';
import { resumeStarted } from '../lib/offline/download';

/** Carries on with trail downloads that were cut off. */
export function ResumeSaves() {
  const isOffline = useIsOffline();
  useEffect(() => {
    resumeStarted();
    const listener = AppState.addEventListener('change', (state) => state === 'active' && resumeStarted());
    return () => listener.remove();
  }, [isOffline]);
  return null;
}
