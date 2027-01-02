/** Hiking part of a trail: a section is a trail of its own, linked to the full one. */

import type { LinePoint } from './trailMap';

export const METERS_PER_MILE = 1609.34;
/** Trails longer than this ask "Which part?", even before anyone has added a section. */
const LONG_TRAIL_M = 15_000;
/** People come back the same way on one-way trails up to this long, and hike longer ones through: 10 miles. */
const MAX_RETURN_M = 10 * METERS_PER_MILE;
const FEET_PER_METER = 3.28084;
/** The climb the other way is told when it differs by more than this much, and this share of the larger one. */
const OTHER_WAY_M = 60;
const OTHER_WAY_SHARE = 0.25;
/** How far from a named point a position can be and still go by its name. */
const NEAR_POINT_M = 300;
/** The longest section name the server takes. */
const MAX_NAME_LENGTH = 100;
/** Lengths are shown rounded, so typing the length shown must not count as past the end. */
const ROUNDING_M = 0.05 * METERS_PER_MILE + 1;

export interface TrailSummary {
  id: number;
  name: string;
  length_m?: number | null;
  /** It doesn't come back to where it starts. */
  is_one_way?: boolean;
  /** The loop on a one-way trail, which is walked once. The path to it, and on from it, is walked twice. */
  loop_m?: number | null;
  /** How far along the line that loop starts. Without it, the loop is at the far end. */
  loop_start_m?: number | null;
  bike_in_m?: number | null;
  /** It is a loop, and a part of it isn't on the map. */
  is_open_loop?: boolean;
  /** The full trail, when this is a section of one. */
  parent?: { id: number; name: string } | null;
  section_count?: number;
  /** The park or forest it is in. Null when that isn't sure. */
  area?: string | null;
  /** The state or province. */
  region?: string | null;
  /** A closure notice is in force. */
  is_closed?: boolean;
  /** Only in search: the peak, viewpoint, waterfall or pass along it that it was found by. */
  matched_place?: string | null;
  /** Only on the trail's page. */
  elevation?: Elevation | null;
}

/** Metres climbed and descended in the direction of the trail's line. */
export interface Elevation {
  up_m: number;
  down_m: number;
  low_m: number;
  high_m: number;
  /** All the climbing on a path to a loop: there, around and back. */
  round_trip_up_m?: number;
}

export interface Section {
  id: number;
  name: string;
  start_m: number;
  end_m: number;
  length_m: number;
  is_one_way?: boolean;
  rating: number | null;
  rating_count: number;
}

export interface TrailPoint {
  id: number;
  name: string;
  kind: string;
  distance_m: number;
}

export interface TrailSections {
  trail: { id: number; name: string; length_m: number; is_one_way?: boolean; loop_m?: number | null };
  sections: Section[];
  points: TrailPoint[];
  line: LinePoint[];
}

export interface Range {
  start_m: number;
  end_m: number;
  /** The places someone picked. Several can share a spot, so the distance alone doesn't say which. */
  start_name?: string;
  end_name?: string;
}

export interface Suggestion extends Range {
  trail: { id: number; name: string; length_m: number; is_one_way?: boolean };
  name: string;
  existing_section: { id: number; name: string } | null;
  /** The hike covered all of the trail, usually with other paths too. */
  is_whole?: boolean;
}

/** What was hiked: a trail or section that exists, or a stretch that may still need creating. */
export type Part = { name: string; length_m?: number | null; is_one_way?: boolean } & ({ id: number } | Range);

/** The name a hiker gave the route of an unmatched hike, and what an admin said to it. */
export interface RouteProposal {
  name: string;
  status: 'pending' | 'approved' | 'declined';
  note: string | null;
}

/** A ranked hike whose recording was trimmed and doesn't follow all of its trail any more. */
export interface OffTrail {
  activity_id: string;
  trail: { id: number; name: string };
  /** The recording is on other trails too. */
  is_one_of_several: boolean;
}

/** A trail, or part of one, that a recorded hike went along. */
export interface HikedTrail extends Suggestion {
  is_whole: boolean;
  /** How much of the hike was on it, from 0 to 1. */
  share: number;
}

/** "3.8 mi one way", or "3.8 mi" for a loop: how long the trail itself is, whichever way people hike it. */
export function lineLength({ length_m, is_one_way }: { length_m: number; is_one_way?: boolean }): string {
  return `${(length_m / METERS_PER_MILE).toFixed(1)} mi${is_one_way ? ' one way' : ''}`;
}

/** "all 1.3 mi one way" or "1.8 of 3.8 mi one way", for how much of a trail was hiked. */
export function hikedLength({ is_whole, start_m, end_m, trail }: Pick<Suggestion, 'is_whole' | 'start_m' | 'end_m' | 'trail'>): string {
  return is_whole ? `all ${lineLength(trail)}` : `${((end_m - start_m) / METERS_PER_MILE).toFixed(1)} of ${lineLength(trail)}`;
}

/** What a trail's length needs to be read. */
type Length = Pick<TrailSummary, 'length_m' | 'is_one_way' | 'loop_m' | 'is_open_loop' | 'parent' | 'bike_in_m'>;

/** Short one-way trails are hiked there and back. The distance and the climb have to agree on this. */
export function howHiked({ length_m, is_one_way, loop_m, is_open_loop, parent }: Length) {
  if (!is_one_way) return 'around';
  if (is_open_loop && !parent) return 'part of a loop';
  const wayBack = (length_m ?? 0) - (loop_m ?? 0);
  return parent || wayBack > MAX_RETURN_M ? 'one way' : 'round trip';
}

/** "4.1 mi round trip", as other sites count it, "12.5 mi one way" for sections and long trails, or "at least 3.2 mi" for a loop with a part missing. */
export function trailDistance(trail: Length): string | null {
  const { length_m } = trail;
  if (!length_m) return null;
  const miles = (meters: number) => `${(meters / METERS_PER_MILE).toFixed(1)} mi`;
  const how = howHiked(trail);
  if (how === 'around') return miles(length_m);
  if (how === 'part of a loop') return `at least ${miles(length_m)}`;
  return how === 'one way' ? `${miles(length_m)} one way` : `${miles(2 * length_m - (trail.loop_m ?? 0))} round trip`;
}

/**
 * "2,110 ft elevation gain", for the same hike as `trailDistance`: all the climbing there and back, or
 * one way in the direction of the line. Then "4,300 ft elevation gain, 900 ft the other
 * way" if that differs a lot.
 */
export function trailClimb(trail: Length & Pick<TrailSummary, 'elevation'>): string | null {
  if (!trail.elevation || !trail.length_m) return null;
  const { up_m, down_m, round_trip_up_m } = trail.elevation;
  const how = howHiked(trail);
  if (how === 'round trip') return `${elevationFeet(round_trip_up_m ?? up_m + down_m)} elevation gain`; // What goes down has to be climbed on the way back
  const difference = Math.abs(up_m - down_m);
  const differs = how === 'one way' && difference > OTHER_WAY_M && difference > OTHER_WAY_SHARE * Math.max(up_m, down_m);
  return `${elevationFeet(up_m)} elevation gain${differs ? `, ${elevationFeet(down_m)} the other way` : ''}`;
}

/** "2.3 mi bike in each way", for a trail cars can't get to. */
export function bikeIn(trail: Length): string | null {
  return trail.bike_in_m ? `${(trail.bike_in_m / METERS_PER_MILE).toFixed(1)} mi bike in each way` : null;
}

/**
 * For a trail's page: its distance and climb. Which short trails people hike through, with a
 * ride back, can't be told from the map, so those say both: "4.1 mi round trip, 2,100 ft elevation gain"
 * and "2.1 mi one way". The comma keeps the climb with the walk it is for.
 */
export function pageFacts(trail: Length & Pick<TrailSummary, 'elevation'>): string[] {
  const facts = [trailDistance(trail), trailClimb(trail)].filter((fact) => fact !== null);
  // Ridden to where the walk starts, so not part of its distance
  const ride = [bikeIn(trail)].filter((fact) => fact !== null);
  if (!trail.length_m || howHiked(trail) !== 'round trip') return [...facts, ...ride];
  const roundTrip = facts.join(', ');
  const walk = trail.loop_m ? [roundTrip] : [roundTrip, `${(trail.length_m / METERS_PER_MILE).toFixed(1)} mi one way`];
  return [...walk, ...ride];
}

// The server's smallest change that counts as climbing: see services/elevation.py
const MIN_CHANGE_M = 2;

/** Climbing and descending up to each height, ending at the totals the server worked out. */
function climbedSoFar(heights: number[], totalUp: number, totalDown: number) {
  let last = heights[0];
  let up = 0;
  let down = 0;
  const soFar = heights.map((height) => {
    const change = height - last;
    if (Math.abs(change) > MIN_CHANGE_M) {
      up += Math.max(change, 0);
      down += Math.max(-change, 0);
      last = height;
    }
    return { up, down };
  });
  // The chart has fewer heights than the totals came from, so it misses some bumps
  return soFar.map((at) => ({ up: up ? (at.up / up) * totalUp : 0, down: down ? (at.down / down) * totalDown : 0 }));
}

// Grades from which a stretch is shaded as a climb or a steep one
const HILLY = 0.08;
const STEEP = 0.15;

/**
 * What the elevation chart draws for the same hike as `trailDistance`: its heights from
 * start to finish, how far that is, the climbing and descending, and how steep each step
 * between heights is (0 gentle, 1 hilly, 2 steep). `profile` and `profileAt`, how far
 * along the line each height is, are what the server sends.
 */
export function elevationWalk(trail: Length & { length_m: number }, elevation: Elevation, profile: number[], profileAt: number[] = []) {
  const { up_m, down_m, round_trip_up_m } = elevation;
  const isRoundTrip = howHiked(trail) === 'round trip';
  // The server already sends a path to a loop there, around and back
  const thereAndBack = (values: number[]) => (isRoundTrip && !trail.loop_m ? [...values, ...[...values].reverse()] : values);
  const heights = thereAndBack(profile);
  const meters = isRoundTrip ? 2 * trail.length_m - (trail.loop_m ?? 0) : trail.length_m;
  const total = round_trip_up_m ?? up_m + down_m;
  const step = meters / (heights.length - 1);
  return {
    heights,
    at: thereAndBack(profileAt),
    meters,
    gain: elevationFeet(isRoundTrip ? total : up_m),
    loss: elevationFeet(isRoundTrip ? total : down_m),
    soFar: climbedSoFar(heights, isRoundTrip ? total : up_m, isRoundTrip ? total : down_m),
    steepness: heights.slice(1).map((height, i) => {
      const grade = Math.abs(height - heights[i]) / step;
      return grade >= STEEP ? 2 : grade >= HILLY ? 1 : 0;
    }),
  };
}

/** "2,110 ft", to the nearest 10. */
export const elevationFeet = (meters: number) => {
  const rounded = Math.round((meters * FEET_PER_METER) / 10) * 10;
  return rounded === 0 ? 'under 10 ft' : `${rounded.toLocaleString('en-US')} ft`;
};

/** Whether to ask which part of the trail was hiked. */
export function hasParts(trail: TrailSummary): boolean {
  if (trail.parent) return false;
  return (trail.section_count ?? 0) > 0 || (trail.length_m ?? 0) > LONG_TRAIL_M;
}

/** People hike trails both ways; a section always runs in the trail's own direction. */
export function toRange(a: number, b: number): Range {
  return { start_m: Math.min(a, b), end_m: Math.max(a, b) };
}

/** Reads a typed mile marker as metres along the trail. Null if it isn't a place on the trail. */
export function parseMile(text: string, trailLength: number): number | null {
  const value = text.trim().replace(',', '.');
  if (!/^(\d+\.?\d*|\.\d+)$/.test(value)) return null;
  const meters = Number(value) * METERS_PER_MILE;
  return meters <= trailLength + ROUNDING_M ? Math.min(meters, trailLength) : null;
}

export const toMileText = (meters: number) => (meters / METERS_PER_MILE).toFixed(1);

/** The closest named point, if there is one close enough to describe this position. */
export function pointAt(points: TrailPoint[], meters: number): TrailPoint | null {
  const distance = (point: TrailPoint) => Math.abs(point.distance_m - meters);
  const closest = points.reduce<TrailPoint | null>((best, p) => (!best || distance(p) < distance(best) ? p : best), null);
  return closest && distance(closest) <= NEAR_POINT_M ? closest : null;
}

export function searchPoints(points: TrailPoint[], query: string): TrailPoint[] {
  const words = query.trim().toLowerCase().split(/\s+/);
  return points.filter((point) => words.every((word) => point.name.toLowerCase().includes(word)));
}

/** Most ranked first. */
export const byPopularity = (a: Section, b: Section) => b.rating_count - a.rating_count || a.start_m - b.start_m;

/** Best first, with sections nobody has ranked at the end. */
export const byRating = (a: Section, b: Section) => (b.rating ?? -1) - (a.rating ?? -1) || a.start_m - b.start_m;

/** "the John Muir Trail", but "Half Dome". */
export function withArticle(name: string): string {
  return /^the\b/i.test(name) || !/\b(trail|path|route|loop|way|track)$/i.test(name) ? name : `the ${name}`;
}

/** " on the John Muir Trail", or nothing when the suggested name already starts with the trail's. */
export function onTrail({ name, trail }: Pick<Suggestion, 'name' | 'trail'>): string {
  return name.startsWith(trail.name) ? '' : ` on ${withArticle(trail.name)}`;
}

/** A new section's name when both ends were picked by name. Otherwise the server names it. */
export function pickedName({ start_name, end_name }: Pick<Range, 'start_name' | 'end_name'>): string | undefined {
  if (!start_name || !end_name || start_name === end_name) return undefined;
  const name = `${start_name} to ${end_name}`;
  return name.length <= MAX_NAME_LENGTH ? name : undefined;
}
