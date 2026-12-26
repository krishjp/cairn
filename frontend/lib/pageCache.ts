/**
 * The last pages seen, kept on the phone so they show at once, also without a connection.
 * They hold other hikers' reviews, so they go when their hiker signs out, and soon get old.
 */

import { Directory, File, Paths } from 'expo-file-system';

const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

/** The system may empty this folder, and leaves it out of backups. */
const folder = () => new Directory(Paths.cache, 'pages');

export function readCached<T>(page: string, userId?: string): T | null {
  try {
    const file = new File(folder(), `${page}.json`);
    if (!file.exists) return null;
    const kept = JSON.parse(file.textSync());
    return kept.userId === userId && Date.now() - kept.at < MAX_AGE_MS ? kept.data : null;
  } catch {
    return null;
  }
}

export function writeCached(page: string, userId: string | undefined, data: unknown) {
  if (!userId) return;
  try {
    folder().create({ intermediates: true, idempotent: true });
    const file = new File(folder(), `${page}.json`);
    file.create({ overwrite: true });
    file.write(JSON.stringify({ userId, at: Date.now(), data }));
  } catch (e) {
    console.warn('Could not keep this page:', e);
  }
}

export function clearCached() {
  try {
    if (folder().exists) folder().delete();
  } catch (e) {
    console.warn('Could not clear kept pages:', e);
  }
}
