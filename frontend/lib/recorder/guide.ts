/** Where a hiker is along the trail they set out on. No native imports, so it can be tested in plain Node. */
import { howHiked, type TrailSummary } from '../sections';
import type { LinePoint } from '../trailMap';
import { metersBetween } from './export';

export interface Position {
  lat: number;
  lon: number;
  acc: number | null;
  t: number;
}

/** The whole walk, there and back where it is one: each point with how far into the walk it is. */
export interface Walk {
  points: LinePoint[];
  meters: number;
  isRoundTrip: boolean;
}

export interface Progress {
  /** Metres into the walk, or null until the hiker has been on the trail. */
  along: number | null;
  /** Metres from the trail. */
  away: number;
  /** They set out from the line's far end. */
  isReversed: boolean;
  /** When they first strayed, and whether it has lasted long enough to say so. */
  strayedAt: number | null;
  isOff: boolean;
}

/** Further than this from the trail is off it. GPS alone can be this wrong for a while. */
const OFF_M = 50;
const BACK_ON_M = 35;
/** A stray fix or a short way round a fallen tree shouldn't set off a warning. */
const OFF_AFTER_MS = 45_000;
/** How far behind and ahead of the last place to look, so that the way back isn't taken for the way there. */
const BEHIND_M = 150;
const AHEAD_M = 500;
/** The server measures where a loop starts on its own. */
const ROUNDING_M = 1;
/** Places this much further than the nearest are as good as it. */
const AS_NEAR_M = 12;

/** The line with a point this far along it, unless it has one there. */
function withPointAt(line: LinePoint[], at: number): LinePoint[] {
  const next = line.findIndex((point) => point[2] >= at);
  if (next < 1 || line[next][2] - at < ROUNDING_M || at - line[next - 1][2] < ROUNDING_M) return line;
  const [a, b] = [line[next - 1], line[next]];
  const share = (at - a[2]) / (b[2] - a[2]);
  const point: LinePoint = [a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1]), at];
  return [...line.slice(0, next), point, ...line.slice(next)];
}

export function walkOf(line: LinePoint[], trail: Parameters<typeof howHiked>[0] & Pick<TrailSummary, 'loop_start_m'>, isReversed = false): Walk {
  const length = line[line.length - 1][2];
  const out: LinePoint[] = isReversed ? [...line].reverse().map(([lon, lat, at]) => [lon, lat, length - at]) : line;
  const isRoundTrip = howHiked(trail) === 'round trip';
  if (!isRoundTrip) return { points: out, meters: length, isRoundTrip };
  // The loop is walked once, and the path to it and on from it twice
  const loop = trail.loop_m ?? 0;
  const back = length - loop;
  const start = trail.loop_start_m ?? back;
  const loopStart = isReversed ? length - start - loop : start;
  const home: LinePoint[] = [];
  // Simplifying the line can have taken out the points where the loop starts and stops
  const whole = loop ? withPointAt(withPointAt(out, loopStart), loopStart + loop) : out;
  for (const [lon, lat, at] of [...whole].reverse()) {
    if (at >= loopStart + loop - ROUNDING_M) home.push([lon, lat, length + (length - at)]);
    else if (at <= loopStart + ROUNDING_M) home.push([lon, lat, length + (back - at)]);
  }
  return { points: [...out, ...home], meters: length + back, isRoundTrip };
}

/** Each stretch of the walk, with how near it comes and how far in that is. */
function nearest(walk: Walk, { lat, lon }: Position, from: number, to: number) {
  const east = 111_320 * Math.cos((lat * Math.PI) / 180);
  const north = 110_574;
  const found: { away: number; along: number }[] = [];
  for (let i = 1; i < walk.points.length; i++) {
    const [ax, ay, a] = walk.points[i - 1];
    const [bx, by, b] = walk.points[i];
    if (b < from || a > to) continue;
    const x = (ax - lon) * east;
    const y = (ay - lat) * north;
    const dx = (bx - ax) * east;
    const dy = (by - ay) * north;
    const squared = dx * dx + dy * dy;
    const share = squared === 0 ? 0 : Math.min(1, Math.max(0, -(x * dx + y * dy) / squared));
    found.push({ away: Math.hypot(x + share * dx, y + share * dy), along: a + share * (b - a) });
  }
  const away = found.reduce((least, place) => Math.min(least, place.away), Infinity);
  return { away, places: found.filter((place) => place.away <= away + AS_NEAR_M) };
}

/**
 * Of places equally near, the one that follows on from where the hiker was: a little
 * ahead before the same distance behind.
 */
function following(places: { away: number; along: number }[], along: number | null) {
  const cost = (at: number) => (along === null ? at : at >= along - 15 ? Math.abs(at - along) : (along - at) * 3);
  return places.reduce((best, place) => (cost(place.along) < cost(best.along) ? place : best));
}

export const START: Progress = { along: null, away: Infinity, isReversed: false, strayedAt: null, isOff: false };

/** Whether someone who has just set out is at the far end of the line, to walk it the other way. */
export function startsAtEnd(line: LinePoint[], position: Position): boolean {
  const from = ([lon, lat]: LinePoint) => metersBetween(position, { lat, lon });
  const end = from(line[line.length - 1]);
  return end < 200 && end + 50 < from(line[0]);
}

/** Where the hiker is after one more position. */
export function follow(walk: Walk, progress: Progress, position: Position): Progress {
  const { along } = progress;
  let near = along === null ? nearest(walk, position, 0, walk.meters) : nearest(walk, position, along - BEHIND_M, along + AHEAD_M);
  // Lost from where they were: a shortcut, or back after a long stretch with no fix
  if (along !== null && near.away > OFF_M) {
    const anywhere = nearest(walk, position, 0, walk.meters);
    if (anywhere.away < near.away - AS_NEAR_M) near = anywhere;
  }
  const slack = Math.min(position.acc ?? 0, 30);
  const isOnTrail = near.away <= OFF_M + slack;
  const strayedAt = near.away <= BACK_ON_M + slack ? null : isOnTrail ? progress.strayedAt : progress.strayedAt ?? position.t;
  return {
    ...progress,
    along: isOnTrail ? following(near.places, along).along : along,
    away: near.away,
    strayedAt,
    isOff: isOffSince(strayedAt, position.t),
  };
}

/** By the clock, as someone who has stopped off the trail gets no new positions. */
export const isOffSince = (strayedAt: number | null, now: number) => strayedAt !== null && now - strayedAt >= OFF_AFTER_MS;
