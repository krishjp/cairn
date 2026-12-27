/** The reviews waiting on this phone. See pendingReviews.ts. */
import { useSyncExternalStore } from 'react';
import type { ApiOptions } from './api';
import { isWaiting, type PendingReview, sendReview } from './pendingReviews';
import { isWorthRetrying } from './recorder/outbox';
import { readReviews, writeReviews } from './reviewStore';

type Api = (path: string, options?: Omit<ApiOptions, 'token'>) => Promise<any>;

let reviews: PendingReview[] | null = null;
let isSending = false;
const listeners = new Set<() => void>();

const all = () => (reviews ??= readReviews());

function set(next: PendingReview[]) {
  reviews = next;
  writeReviews(next);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const useReviews = () => useSyncExternalStore(subscribe, all, all);

const isSameHike = (a: PendingReview, b: Pick<PendingReview, 'activityId' | 'sessionId'>) =>
  (!!a.activityId && a.activityId === b.activityId) || (a.sessionId !== undefined && a.sessionId === b.sessionId);

/** Keeps one to send. It takes the place of any already waiting for the same hike. */
export function addReview(review: Omit<PendingReview, 'id'>) {
  const older = all().find((each) => each.userId === review.userId && isSameHike(each, review));
  // The first one's base: nothing newer has been seen since
  const base = older && !older.sentRouteId ? older.base : review.base;
  set([...all().filter((each) => each !== older), { ...review, base, id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}` }]);
}

export const removeReview = (id: string) => set(all().filter((each) => each.id !== id));

/** The hiker chose their own over what the server has. */
export const keepMine = (id: string) => set(all().map((each) => (each.id === id && each.theirs ? { ...each, base: each.theirs, theirs: undefined } : each)));

/** A recording reached the server: its review now has a hike to go on. */
export function recordingWasSent(sessionId: number, activityId: string | undefined) {
  if (!all().some((each) => each.sessionId === sessionId)) return;
  set(all().map((each) => (each.sessionId !== sessionId ? each : activityId ? { ...each, activityId, sessionId: undefined } : { ...each, error: 'Find this hike in your rankings to review it.' })));
}

export async function sendReviews(userId: string, api: Api) {
  if (isSending) return;
  isSending = true;
  try {
    for (const { id } of all().filter((each) => each.userId === userId && isWaiting(each))) {
      const pending = all().find((each) => each.id === id);
      if (!pending) continue;
      const replace = (next: PendingReview | null) => set(all().flatMap((each) => (each.id !== id ? [each] : next ? [next] : [])));
      try {
        replace(await sendReview(pending, api, replace));
      } catch (e: any) {
        if (isWorthRetrying(e?.status)) return;
        replace({ ...pending, error: e.message });
      }
    }
  } finally {
    isSending = false;
  }
}
