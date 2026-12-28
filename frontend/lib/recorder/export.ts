import type { BatteryRow, SessionSummary, StoredPoint } from './store';

const iso = (t: number) => new Date(t).toISOString();

/** GPX 1.1, one <trkseg> per uninterrupted stretch. */
export function toGpx(name: string, points: StoredPoint[]): string {
  const segments = new Map<number, string[]>();
  for (const p of points) {
    const ele = p.ele === null ? '' : `<ele>${p.ele.toFixed(1)}</ele>`;
    const line = `      <trkpt lat="${p.lat.toFixed(7)}" lon="${p.lon.toFixed(7)}">${ele}<time>${iso(p.t)}</time></trkpt>`;
    const segment = segments.get(p.segment);
    if (segment) segment.push(line);
    else segments.set(p.segment, [line]);
  }
  const body = [...segments.values()].map((lines) => `    <trkseg>\n${lines.join('\n')}\n    </trkseg>\n`).join('');
  const safeName = name.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Ometto" xmlns="http://www.topografix.com/GPX/1/1">
  <trk>
    <name>${safeName}</name>
${body}  </trk>
</gpx>
`;
}

/** The server takes up to 10 MB and 100,000 points; these leave some room. */
export const UPLOAD_MAX_POINTS = 90_000;
export const UPLOAD_MAX_BYTES = 9.5 * 1024 * 1024;

/**
 * The GPX to add a recording to an account. A very long one is thinned evenly, keeping both ends of
 * every segment. The same points always give the same file, so sending it again is safe.
 */
export function uploadGpx(name: string, points: StoredPoint[], maxPoints = UPLOAD_MAX_POINTS, maxBytes = UPLOAD_MAX_BYTES): string {
  const isEnd = (p: StoredPoint, i: number) => points[i - 1]?.segment !== p.segment || points[i + 1]?.segment !== p.segment;
  for (let step = Math.max(1, Math.ceil(points.length / maxPoints)); ; step *= 2) {
    const kept = step === 1 ? points : points.filter((p, i) => i % step === 0 || isEnd(p, i));
    const gpx = toGpx(name, kept);
    // Plain ASCII apart from the name, so characters and bytes are as good as equal
    if ((gpx.length <= maxBytes && kept.length <= maxPoints) || step > points.length) return gpx;
  }
}

const csv = (header: string[], rows: (string | number | null)[][]) =>
  [header, ...rows].map((row) => row.map((v) => v ?? '').join(',')).join('\n') + '\n';

export function toBatteryCsv(session: SessionSummary, rows: BatteryRow[]): string {
  return csv(
    ['time', 'elapsed_s', 'preset', 'event', 'battery_pct', 'battery_state', 'low_power_mode', 'app_state', 'points', 'wakeups'],
    rows.map((r) => [
      iso(r.t),
      Math.round((r.t - session.startedAt) / 1000),
      session.preset,
      r.event,
      r.level === null ? null : Math.round(r.level * 100),
      r.state,
      r.lowPower,
      r.appState,
      r.points,
      r.wakeups,
    ])
  );
}

export function toPointsCsv(points: StoredPoint[]): string {
  return csv(
    ['time', 'segment', 'lat', 'lon', 'ele_m', 'accuracy_m'],
    points.map((p) => [iso(p.t), p.segment, p.lat, p.lon, p.ele, p.acc])
  );
}

/** Straight-line distance in metres. */
export function metersBetween(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const h =
    Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 2 * 6371008.8 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Length of the track in metres, not counting the gaps between segments. */
export function trackMeters(points: StoredPoint[]): number {
  let total = 0;
  for (let i = 1; i < points.length; i++) {
    if (points[i - 1].segment === points[i].segment) total += metersBetween(points[i - 1], points[i]);
  }
  return total;
}

/** Slower than this between two points counts as standing still, as on the server. */
const MIN_MOVING_MPS = 1 / 3.6;

/**
 * The one place a hike's numbers come from. Time and distance are counted within segments only,
 * so pauses and stretches where nothing was recorded add to neither.
 */
export function trackStats(points: StoredPoint[]): { meters: number; hikingMs: number; movingMs: number } {
  let hikingMs = 0;
  let movingMs = 0;
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1];
    const b = points[i];
    if (a.segment !== b.segment) continue;
    const ms = b.t - a.t;
    hikingMs += ms;
    if (ms > 0 && metersBetween(a, b) / (ms / 1000) >= MIN_MOVING_MPS) movingMs += ms;
  }
  return { meters: trackMeters(points), hikingMs, movingMs };
}

type Kept = { trimFrom: number | null; trimTo: number | null };

/** The points that count as the hike: all of them unless it was trimmed. */
export function keptPoints(points: StoredPoint[], { trimFrom, trimTo }: Kept): StoredPoint[] {
  if (trimFrom === null && trimTo === null) return points;
  return points.filter((p) => p.t >= (trimFrom ?? -Infinity) && p.t <= (trimTo ?? Infinity));
}

/** Start to end, breaks included. */
export function totalMs(session: Kept & { startedAt: number; endedAt: number | null; pausedAt: number | null }, now: number): number {
  const end = session.trimTo ?? session.endedAt ?? session.pausedAt ?? now;
  return Math.max(0, end - (session.trimFrom ?? session.startedAt));
}

/** The point about `ms` later (or earlier, if negative), and always at least one along. */
export function stepIndex(points: { t: number }[], index: number, ms: number): number {
  const direction = Math.sign(ms);
  const target = points[index].t + ms;
  let i = index + direction;
  while (i > 0 && i < points.length - 1 && (points[i].t - target) * direction < 0) i += direction;
  return Math.min(points.length - 1, Math.max(0, i));
}

function hikeSummary(session: SessionSummary, kept: StoredPoint[]) {
  const stats = trackStats(kept);
  return {
    meters: Math.round(stats.meters),
    hikingSeconds: Math.round(stats.hikingMs / 1000),
    movingSeconds: Math.round(stats.movingMs / 1000),
    totalSeconds: Math.round(totalMs(session, session.endedAt ?? session.startedAt) / 1000),
  };
}

/** The files that go into an export, by name. */
export function exportFiles(session: SessionSummary, points: StoredPoint[], battery: BatteryRow[]): Record<string, string> {
  // Which account it went to, and its id there, are nobody's business in a file that gets shared
  const { setup, points: pointCount, addedBy, recordingId, ...rest } = session;
  const kept = keptPoints(points, session);
  return {
    'track.gpx': toGpx(`Ometto ${iso(session.startedAt)} (${session.preset})`, kept),
    'battery.csv': toBatteryCsv(session, battery),
    'points.csv': toPointsCsv(points),
    'session.json': JSON.stringify(
      // trackMeters and points.csv cover everything recorded; track.gpx and `hike` leave out what was trimmed off
      { ...rest, pointCount, trackMeters: Math.round(trackMeters(points)), hike: hikeSummary(session, kept), setup: JSON.parse(setup) },
      null,
      2
    ),
  };
}
