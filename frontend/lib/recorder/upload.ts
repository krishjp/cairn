import { File, Paths } from 'expo-file-system';
import type { ApiOptions } from '../api';
import type { OffTrail } from '../sections';
import { keptPoints, trackMeters, uploadGpx } from './export';
import { getStore } from './task';

type Api = <T = any>(path: string, options?: Omit<ApiOptions, 'token'>) => Promise<T>;

export interface Added {
  /** The trail the track follows, or null if it needs sorting. */
  routeId: number | null;
  /** The hike it became, to review. */
  activityId?: string;
  trailName: string | null;
  alreadyLogged: boolean;
  /** The hike was there, and now has this track. */
  updated: boolean;
  /** Trails it stays on because they are ranked, although the track doesn't follow them any more. */
  offTrail: OffTrail[];
}

/**
 * Add a finished recording to the signed-in user's hikes. The recording stays on the phone.
 * Trying again is safe, also after trimming: the server knows the recording by its id and
 * updates the hike.
 */
export async function addToHikes(sessionId: number, userId: string, api: Api): Promise<Added> {
  const store = getStore();
  const session = store.get(sessionId);
  if (!session || session.endedAt === null) throw new Error('This recording is not finished.');
  const points = keptPoints(store.points(sessionId), session);
  if (trackMeters(points) === 0) throw new Error('This recording is too short to add: it has no distance.');

  const date = new Date(session.startedAt).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  const file = new File(Paths.cache, `ometto-hike-${session.id}.gpx`);
  file.create({ overwrite: true });
  let result: any;
  try {
    file.write(uploadGpx(`Hike on ${date}`, points));
    const body = new FormData();
    body.append('recording_id', session.recordingId);
    // React Native uploads a file from its uri.
    body.append('file', { uri: file.uri, name: file.name, type: 'application/gpx+xml' } as any);
    result = await api('/activities/gpx', { method: 'POST', body });
  } finally {
    // The recording is what stays on the phone, so that deleting it leaves no copy
    file.delete();
  }
  const routeId: number | null = result.route_id ?? null;
  store.markAdded(sessionId, userId, routeId, Date.now());

  // Only for the message, so not worth failing over
  const trail = routeId === null ? null : await api(`/ranking/route/${routeId}`).catch(() => null);
  return { routeId, ...(result.activity && { activityId: result.activity.id }), trailName: trail?.name ?? null, alreadyLogged: result.already_logged, updated: result.updated ?? false, offTrail: result.off_trail ?? [] };
}
