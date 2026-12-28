/** Hikes waiting to be added until Ometto can be reached. */

export interface OutboxDeps<Result> {
  /** Ids of the recordings this person is waiting to add, oldest first. */
  waiting: (userId: string) => number[];
  send: (sessionId: number) => Promise<Result>;
  /** Stops waiting: trying again would get the same answer. */
  giveUp: (sessionId: number) => void;
}

export interface Sent<Result> {
  sending: number | null;
  results: Record<number, Result>;
  /** Why a hike was not added, for those that won't be tried again. */
  errors: Record<number, string>;
}

/** No answer, a server that is down or busy, or a sign-in that has run out: it can still be added later. */
export const isWorthRetrying = (status: number | undefined) => status === 0 || status === 401 || status === 429 || (status ?? 0) >= 500;

export function createOutbox<Result>(deps: OutboxDeps<Result>) {
  let state: Sent<Result> = { sending: null, results: {}, errors: {} };
  let running: Promise<void> | null = null;
  const listeners = new Set<() => void>();
  const set = (next: Partial<Sent<Result>>) => {
    state = { ...state, ...next };
    listeners.forEach((listener) => listener());
  };

  async function sendAll(userId: string) {
    const tried = new Set<number>();
    // Looked up again each time, so that one queued meanwhile goes too and a cancelled one doesn't
    for (;;) {
      const id = deps.waiting(userId).find((waiting) => !tried.has(waiting));
      if (id === undefined) return;
      tried.add(id);
      const { [id]: _, ...errors } = state.errors;
      set({ sending: id, errors });
      try {
        const result = await deps.send(id);
        set({ results: { ...state.results, [id]: result } });
      } catch (e: any) {
        if (isWorthRetrying(e?.status)) return;
        deps.giveUp(id);
        set({ errors: { ...state.errors, [id]: e.message } });
      }
    }
  }

  return {
    /** Sends what is waiting. Asked again while it is at it, it carries on as it was. */
    flush(userId: string): Promise<void> {
      running ??= sendAll(userId).finally(() => {
        running = null;
        set({ sending: null });
      });
      return running;
    },
    getState: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
