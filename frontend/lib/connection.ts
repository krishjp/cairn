/** Whether Ometto can be reached, going by how the app's own requests end. */

let isOffline = false;
let lastAnswerAt = 0;
const listeners = new Set<() => void>();

function set(next: boolean) {
  if (next === isOffline) return;
  isOffline = next;
  listeners.forEach((listener) => listener());
}

/** Any answer counts, also an error. */
export function answered(now = Date.now()) {
  lastAnswerAt = now;
  set(false);
}

/** Says nothing when another request got an answer after this one had started. */
export function gotNoAnswer(startedAt: number) {
  if (lastAnswerAt <= startedAt) set(true);
}

export const getIsOffline = () => isOffline;

export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * For something that couldn't be loaded: says when to load it again. Once for each time the connection
 * was lost, and also when the failure comes only after it is back.
 */
export function reloadDecider() {
  let wasLost = false;
  return (isOffline: boolean, isMissing: boolean) => {
    if (isOffline) wasLost = true;
    else if (wasLost && isMissing) {
      wasLost = false;
      return true;
    }
    return false;
  };
}
