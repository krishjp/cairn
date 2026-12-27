/** Saves a trail from its page: its details, line, route file and map. */
import type { ApiOptions } from '../api';
import type { TrailSections } from '../sections';
import { saveTrail } from './download';
import { readSaved } from './saved';

type Api = <T = any>(path: string, options?: Omit<ApiOptions, 'token'>) => Promise<T>;

export async function keepTrail(trail: any, api: Api): Promise<void> {
  // An imported route is only on this phone
  const own = trail.planned ? readSaved(trail.id) : null;
  const { line, points } = own ?? (await api<TrailSections>(`/routes/${trail.id}/sections`));
  const gpx = own ? own.gpx : await api<string>(`/routes/${trail.id}/gpx`, { asText: true });
  // Other people's reviews and ratings stay off the phone
  const { reviews, hiker_photos, personal_rating, circle_avg, global_rating, ...details } = trail;
  await saveTrail(details, line, points, gpx);
}
