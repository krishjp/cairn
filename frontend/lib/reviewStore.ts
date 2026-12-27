/** Where the reviews waiting to be sent are kept: a file that the phone doesn't clear to make room. */
import { File, Paths } from 'expo-file-system';
import type { PendingReview } from './pendingReviews';

const file = () => new File(Paths.document, 'pending-reviews.json');

export function readReviews(): PendingReview[] {
  try {
    return file().exists ? JSON.parse(file().textSync()) : [];
  } catch (e) {
    console.error('Could not read the waiting reviews:', e);
    return [];
  }
}

export function writeReviews(reviews: PendingReview[]) {
  file().create({ overwrite: true });
  file().write(JSON.stringify(reviews));
}
