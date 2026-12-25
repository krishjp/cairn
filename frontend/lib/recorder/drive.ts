/**
 * Finds a drive at the start or end of a recording, for someone who started in the car or forgot to
 * finish before driving home. Run on a finished track only, and only ever used to suggest a trim.
 */
import { metersBetween } from './export';
import type { StoredPoint } from './store';

/** 25 km/h: well beyond walking or running, sustained. */
const DRIVE_MPS = 25 / 3.6;
/** Speed is taken across this long, so one bad position can't make it look fast. */
const WINDOW_MS = 60_000;
/** Time at driving speed, added up over stops, before it counts as a drive. */
const SUSTAINED_MS = 120_000;
const POOR_ACCURACY_M = 50;
/** No one moves this fast here, so a point reached and left like this is wrong. */
const IMPOSSIBLE_MPS = 70;
/** Fast stretches with less than this between them are one drive (traffic, lights, fuel). */
const SAME_DRIVE_M = 1000;
/** A drive must reach the end of the recording, give or take this much slow movement. */
const EDGE_M = 1000;
/** There has to be a hike left once the drive is gone. */
const MIN_HIKE_M = 100;

export interface Drive {
  /** At the start: when the drive ended. */
  until: number | null;
  /** At the end: when the drive began. */
  from: number | null;
}

const speed = (a: StoredPoint, b: StoredPoint) => metersBetween(a, b) / Math.max((b.t - a.t) / 1000, 1);

/** Without points too vague to judge by, or ones that jump away and back. */
function clean(points: StoredPoint[]): StoredPoint[] {
  const sharp = points.filter((p) => p.acc === null || p.acc <= POOR_ACCURACY_M);
  return sharp.filter((p, i) => {
    const before = sharp[i - 1];
    const after = sharp[i + 1];
    const jumped = before ? speed(before, p) > IMPOSSIBLE_MPS : true;
    const returned = after ? speed(p, after) > IMPOSSIBLE_MPS : true;
    return !(jumped && returned && (before || after));
  });
}

/** Stretches of consecutive indexes that were covered at driving speed. */
function fastRuns(points: StoredPoint[]): [number, number][] {
  const fast: boolean[] = new Array(points.length).fill(false);
  let j = 0;
  for (let i = 0; i < points.length; i++) {
    j = Math.max(j, i + 1);
    while (j < points.length && points[j].t - points[i].t < WINDOW_MS) j++;
    if (j >= points.length) break;
    if (points[i].segment !== points[j].segment || speed(points[i], points[j]) <= DRIVE_MPS) continue;
    for (let k = i + 1; k <= j; k++) {
      // The window can reach a little into the walking on either side of the drive
      if (speed(points[k - 1], points[k]) > DRIVE_MPS * 0.7) fast[k] = true;
    }
  }
  const runs: [number, number][] = [];
  for (let k = 1; k < points.length; k++) {
    if (!fast[k]) continue;
    const last = runs[runs.length - 1];
    if (last && last[1] === k - 1) last[1] = k;
    else runs.push([k - 1, k]);
  }
  return runs;
}

export function detectDrive(track: StoredPoint[]): Drive | null {
  const points = clean(track);
  const along = [0];
  for (let i = 1; i < points.length; i++) {
    along.push(along[i - 1] + (points[i - 1].segment === points[i].segment ? metersBetween(points[i - 1], points[i]) : 0));
  }

  const drives: { first: number; last: number; fastMs: number }[] = [];
  for (const [first, last] of fastRuns(points)) {
    const length = points[last].t - points[first].t;
    const previous = drives[drives.length - 1];
    if (previous && along[first] - along[previous.last] <= SAME_DRIVE_M) {
      previous.last = last;
      previous.fastMs += length;
    } else {
      drives.push({ first, last, fastMs: length });
    }
  }
  const real = drives.filter((d) => d.fastMs >= SUSTAINED_MS);

  const total = along[along.length - 1] ?? 0;
  // On a short hike a drive can be near both ends. It belongs to the one with less walking beyond it.
  const before = (d: { first: number }) => along[d.first];
  const after = (d: { last: number }) => total - along[d.last];
  const atStart = real.find((d) => before(d) <= EDGE_M && (after(d) > EDGE_M || before(d) < after(d)));
  const atEnd = [...real].reverse().find((d) => after(d) <= EDGE_M && d !== atStart);
  const from = atStart ? atStart.last : 0;
  const to = atEnd ? atEnd.first : points.length - 1;
  if ((!atStart && !atEnd) || along[to] - along[from] < MIN_HIKE_M) return null;
  return { until: atStart ? points[from].t : null, from: atEnd ? points[to].t : null };
}
