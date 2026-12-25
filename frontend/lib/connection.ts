/** Whether Cairn can be reached, going by how the app's own requests end. */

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
