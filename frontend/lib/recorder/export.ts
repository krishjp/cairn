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
<gpx version="1.1" creator="Cairn" xmlns="http://www.topografix.com/GPX/1/1">
  <trk>
    <name>${safeName}</name>
${body}  </trk>
</gpx>
`;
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

/** Length of the track in metres, not counting the gaps between segments. */
export function trackMeters(points: StoredPoint[]): number {
  const rad = Math.PI / 180;
  let total = 0;
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1];
    const b = points[i];
    if (a.segment !== b.segment) continue;
    const h =
      Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
      Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
    total += 2 * 6371008.8 * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  return total;
}

/** The files that go into an export, by name. */
export function exportFiles(session: SessionSummary, points: StoredPoint[], battery: BatteryRow[]): Record<string, string> {
  const { setup, points: pointCount, ...rest } = session;
  return {
    'track.gpx': toGpx(`Cairn ${iso(session.startedAt)} (${session.preset})`, points),
    'battery.csv': toBatteryCsv(session, battery),
    'points.csv': toPointsCsv(points),
    'session.json': JSON.stringify(
      { ...rest, pointCount, trackMeters: Math.round(trackMeters(points)), setup: JSON.parse(setup) },
      null,
      2
    ),
  };
}
