/** The trail a hike is to follow, with what the tracking screen needs of it and no more. */
import type { TrailPoint } from '../sections';
import type { LinePoint } from '../trailMap';

export interface Guide {
  id: number;
  name: string;
  /** Its length and climb, as the trail's page has them. */
  trail: any;
  line: LinePoint[];
  points: TrailPoint[];
}

const KEPT = ['length_m', 'is_one_way', 'loop_m', 'loop_start_m', 'is_open_loop', 'parent', 'elevation', 'elevation_profile', 'elevation_at'];

export function guideOf(trail: any, line: LinePoint[], points: TrailPoint[]): Guide {
  return { id: trail.id, name: trail.name, trail: Object.fromEntries(KEPT.map((key) => [key, trail[key]])), line, points };
}

let pending: Guide | null = null;
/** Set by a trail's Start button, for the record screen it opens. */
export const setPendingGuide = (guide: Guide | null) => {
  pending = guide;
};
export function takePendingGuide(): Guide | null {
  const guide = pending;
  pending = null;
  return guide;
}
