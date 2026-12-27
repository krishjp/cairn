import { useEffect, useState } from 'react';
import { reloadDecider } from '../lib/connection';
import { mayBeStale } from '../lib/keptAnswers';
import { useIsOffline } from './useIsOffline';

/** Loads again by itself, once the connection is back, what couldn't be loaded. */
export function useReloadWhenBack(isMissing: boolean, reload: () => void) {
  const isOffline = useIsOffline();
  const [decide] = useState(reloadDecider);
  useEffect(() => {
    if (decide(isOffline, isMissing || mayBeStale())) reload();
  }, [isOffline, isMissing]);
}
