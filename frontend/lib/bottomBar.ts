/** Whether the page on screen has buttons along its bottom, for what floats there to stay above them. */
import { useSyncExternalStore } from 'react';

let shown = 0;
const listeners = new Set<() => void>();

function count(change: number) {
  shown += change;
  listeners.forEach((listener) => listener());
}

/** Says there is one, until the returned function is called. */
export function showBottomBar() {
  count(1);
  return () => count(-1);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const hasBar = () => shown > 0;

export const useHasBottomBar = () => useSyncExternalStore(subscribe, hasBar, hasBar);
