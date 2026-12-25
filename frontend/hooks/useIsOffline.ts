import { useSyncExternalStore } from 'react';
import { getIsOffline, subscribe } from '../lib/connection';

export const useIsOffline = () => useSyncExternalStore(subscribe, getIsOffline, () => false);
