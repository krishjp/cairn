import { Directory, File, Paths } from 'expo-file-system';
import type { TrailPoint } from '../sections';
import type { LinePoint } from '../trailMap';
import type { Bounds } from './area';

/** A trail kept on the phone, with what a hiker may need on it. No reviews or ratings. */
export interface SavedTrail {
  id: number;
  savedAt: string;
  /** The trail's own page data: name, length, height, alerts */
  trail: any;
  line: LinePoint[];
  points: TrailPoint[];
  /** The route as a file, to export without a connection */
  gpx?: string;
  /** The dated address of the map's tiles. The saved map is only found under this one. */
  tiles: string;
  /** `isStarted`: the hiker asked for it, so it is finished when the app can. */
  parts: { bounds: Bounds; isDone: boolean; isStarted?: boolean }[];
}

export const folder = () => {
  const directory = new Directory(Paths.document, 'saved-trails');
  directory.create({ idempotent: true, intermediates: true });
  return directory;
};

const fileOf = (id: number) => new File(folder(), `${id}.json`);

export function readSaved(id: number): SavedTrail | null {
  try {
    const file = fileOf(id);
    return file.exists ? JSON.parse(file.textSync()) : null;
  } catch {
    return null;
  }
}

export function listSaved(): SavedTrail[] {
  return folder()
    .list()
    .map((entry) => /^(-?\d+)\.json$/.exec(entry.name)?.[1])
    .flatMap((id) => (id ? readSaved(Number(id)) ?? [] : []))
    .sort((a, b) => a.trail.name.localeCompare(b.trail.name));
}

export function writeSaved(saved: SavedTrail) {
  const file = fileOf(saved.id);
  file.create({ overwrite: true });
  file.write(JSON.stringify(saved));
}

export function eraseSaved(id: number) {
  const file = fileOf(id);
  if (file.exists) file.delete();
}
