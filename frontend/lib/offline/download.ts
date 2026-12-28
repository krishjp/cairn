import { File } from 'expo-file-system';
import { offlineStyle, TILES_URL } from '../mapStyle';
import { MAX_ZOOM, MIN_ZOOM, partsOf } from './area';
import { eraseSaved, folder, listSaved, readSaved, SavedTrail, writeSaved } from './saved';

let isNamed = false;

async function maps() {
  const { OfflineManager, TransformRequestManager } = await import('@maplibre/maplibre-react-native');
  if (!isNamed) {
    // OpenFreeMap asks apps that save its maps to say who they are
    TransformRequestManager.addHeader({ name: 'User-Agent', value: 'Ometto' });
    isNamed = true;
  }
  return OfflineManager;
}

/** Where the map's tiles are today. */
async function currentTiles(): Promise<string> {
  const response = await fetch(TILES_URL);
  if (!response.ok) throw new Error('The map could not be reached.');
  return (await response.json()).tiles[0];
}

const packsOf = async (id: number) => (await (await maps()).getPacks()).filter((pack) => pack.metadata.routeId === id);

/** Downloads under way, which outlive the screen that started them. */
const running = new Map<number, { share: number; done: Promise<void>; cancel: () => void }>();
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());

/** Told when a download moves on or ends. */
export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** How far a trail's download is, from 0 to 1, or null when none is under way. */
export const shareOf = (id: number) => running.get(id)?.share ?? null;

/** Saves a trail's details, then every part of its map, one after the other. */
export async function saveTrail(trail: any, line: SavedTrail['line'], points: SavedTrail['points'], gpx?: string): Promise<void> {
  const before = readSaved(trail.id);
  const saved: SavedTrail = {
    id: trail.id,
    savedAt: new Date().toISOString(),
    trail,
    line,
    points,
    gpx: gpx ?? before?.gpx,
    tiles: before?.tiles || (await currentTiles()),
    parts: before?.parts.length ? before.parts : partsOf(line).map((bounds) => ({ bounds, isDone: false })),
  };
  for (const part of saved.parts) part.isStarted = !part.isDone;
  // The details first: they are what matters most, and take no time
  writeSaved(saved);
  await downloadStarted(trail.id);
}

/** Downloads the parts the hiker asked for, taking up where it stopped. */
function downloadStarted(id: number): Promise<void> {
  const already = running.get(id);
  if (already) return already.done;
  const nextPart = () => readSaved(id)?.parts.findIndex((part) => part.isStarted && !part.isDone) ?? -1;
  if (nextPart() < 0) return Promise.resolve();

  let cancel = () => {};
  const job = { share: 0, cancel: () => cancel(), done: Promise.resolve() };
  const removed = new Promise<never>((_, reject) => {
    cancel = () => reject(new Error('Removed.'));
  });
  running.set(id, job);
  const parts = async () => {
    for (let index = nextPart(); index >= 0; index = nextPart()) {
      const { parts } = readSaved(id)!;
      const done = parts.filter((part) => part.isDone).length;
      await Promise.race([
        removed,
        download(id, index, (share) => {
          job.share = (done + share) / parts.length;
          changed();
        }),
      ]);
      const saved = readSaved(id);
      if (!saved) return;
      saved.parts[index] = { ...saved.parts[index], isDone: true, isStarted: false };
      writeSaved(saved);
      job.share = (done + 1) / parts.length;
      changed();
    }
  };
  job.done = parts().finally(() => {
    running.delete(id);
    changed();
  });
  changed();
  return job.done;
}

async function download(id: number, index: number, onProgress: (share: number) => void): Promise<void> {
  const manager = await maps();
  const saved = readSaved(id)!;
  const style = new File(folder(), `style-${id}.json`);
  style.create({ overwrite: true });
  style.write(JSON.stringify(offlineStyle(saved.tiles)));
  // What an earlier run fetched is kept
  const old = (await packsOf(id)).find((pack) => pack.metadata.part === index);
  if (old && (await old.status()).state === 'complete') return;

  await new Promise<void>((resolve, reject) => {
    const progress = (pack: { id: string }, status: { percentage: number; state: string }) => {
      onProgress(status.percentage / 100);
      if (status.state === 'complete') {
        manager.removeListener(pack.id);
        resolve();
      }
    };
    const failed = (pack: { id: string }, error: { message: string }) => {
      manager.removeListener(pack.id);
      reject(new Error(error.message));
    };
    const started = old
      ? manager.addListener(old.id, progress, failed).then(() => old.resume())
      : manager.createPack(
          { mapStyle: style.uri, bounds: saved.parts[index].bounds, minZoom: MIN_ZOOM, maxZoom: MAX_ZOOM, metadata: { routeId: id, part: index } },
          progress,
          failed
        );
    started.catch(reject);
  });
}

/** Finishes what was cut off by closing the app or losing the connection. */
export function resumeStarted() {
  for (const saved of listSaved()) {
    downloadStarted(saved.id).catch(() => {}); // Tried again next time
  }
}

export async function removeSaved(id: number) {
  running.get(id)?.cancel();
  const manager = await maps();
  for (const pack of await packsOf(id)) {
    manager.removeListener(pack.id);
    await manager.deletePack(pack.id);
  }
  const style = new File(folder(), `style-${id}.json`);
  if (style.exists) style.delete();
  eraseSaved(id);
}
