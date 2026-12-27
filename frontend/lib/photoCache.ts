/**
 * Small copies of hikers' photos and profile pictures, kept on the phone, so that lists show them at
 * once and without a connection. They are inside the kept pages' folder, so that they go with the
 * pages when their hiker signs out (see pageCache.ts). The system may empty it too.
 */

import { Directory, File, Paths } from 'expo-file-system';
import { keptPhotoName } from './photoName';

/** About 20 MB. Past this many, the oldest go first. */
const MAX_PHOTOS = 300;

const folder = () => new Directory(Paths.cache, 'pages', 'photos');
const fetching = new Map<string, Promise<string>>();

/** The kept copy, the address itself for what isn't kept, or null for one still to be fetched. */
export function keptPhoto(address: string): string | null {
  const name = keptPhotoName(address);
  if (!name) return address;
  try {
    const file = new File(folder(), name);
    return file.exists ? file.uri : null;
  } catch {
    return address;
  }
}

function prune() {
  const files = folder().list().filter((each) => each instanceof File);
  if (files.length <= MAX_PHOTOS) return;
  files.sort((a, b) => (a.modificationTime ?? 0) - (b.modificationTime ?? 0));
  files.slice(0, files.length - MAX_PHOTOS).forEach((old) => old.delete());
}

/** Fetches a photo once and keeps it. Gives back the address itself if it can't be kept. */
export function keepPhoto(address: string): Promise<string> {
  const name = keptPhotoName(address);
  if (!name) return Promise.resolve(address);
  let waiting = fetching.get(name);
  if (!waiting) {
    waiting = (async () => {
      try {
        folder().create({ intermediates: true, idempotent: true });
        const file = await File.downloadFileAsync(address, new File(folder(), name), { idempotent: true });
        prune();
        return file.uri;
      } catch {
        return address;
      } finally {
        fetching.delete(name);
      }
    })();
    fetching.set(name, waiting);
  }
  return waiting;
}
