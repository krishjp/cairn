/** Where the reviews waiting to be sent are kept. */
import type { PendingReview } from './pendingReviews';

const KEY = 'cairn.pendingReviews';

export function readReviews(): PendingReview[] {
  try {
    return JSON.parse(window.localStorage.getItem(KEY) ?? '[]');
  } catch {
    return [];
  }
}

export function writeReviews(reviews: PendingReview[]) {
  window.localStorage.setItem(KEY, JSON.stringify(reviews));
}
