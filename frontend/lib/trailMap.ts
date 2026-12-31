/** Finding places on a trail's line, and what to draw for it. */
import type { TrailPoint } from './sections';

/** Longitude, latitude, and metres from the start of the trail. */
export type LinePoint = [number, number, number];
export type LngLat = [number, number];
/** West, south, east, north. */
export type Bounds = [number, number, number, number];

/** Around the trail on the map, with room on the right for the zoom buttons. */
export const MAP_PADDING = { top: 32, right: 64, bottom: 32, left: 32 };

/** One of several lines shown together: its first `own` metres are drawn in `color`. */
export interface MapRoute {
  line: LinePoint[];
  own: number;
  color: string;
}

export interface TrailMapProps {
  /** Shown instead of `line` alone when there are several to tell apart. */
  routes?: MapRoute[];
  /** Round off the line's corners. For a recording, whose positions wander. */
  smooth?: boolean;
  line: LinePoint[];
  places: TrailPoint[];
  /** For a saved trail: the address its map was saved from. */
  tiles?: string;
  /** Metres from the start of the trail. Null until chosen. */
  start: number | null;
  end: number | null;
  /** Metres from the start of a point to mark, as the one looked at on a chart. */
  spot?: number | null;
  /** Where photos were taken. */
  pins?: LngLat[];
  /** Answers where to zoom in instead, when too much of the trail is under the finger. */
  onTap: (tap: LngLat, zoom: number) => LngLat | null;
  /** The area on screen, each time it settles. */
  onView: (view: Bounds) => void;
  /** The map can't be drawn on this device. */
  onFail: () => void;
}

/** How close a tap must be, in pixels. A finger covers about 44. */
const PLACE_REACH = 20;
const LINE_REACH = 36;
/** How much trail may be under a finger before a tap is a guess. */
const CLEAR_M = 400;
/** Spots closer than this can't be told apart by zooming in. */
const SAME_PLACE_M = 30;
/** Where a trail passes the same spot twice, taps can't tell which pass was meant. */
const SAME_SPOT = 3;
/** About 30 m. Closer points can share a distance through rounding. */
const JUMP_DEGREES = 0.0003;
/** Whose names show first when there isn't room for all. Junctions and the rest come last. */
const NAMED_FIRST = ['trailhead', 'pass', 'peak', 'waterfall', 'viewpoint'];
/** A map of the whole world at zoom 0 is this wide. */
const WORLD_PX = 512;
const EQUATOR_M = 40_075_017;
/** How far a tap that isn't clear zooms in. */
export const ZOOM_STEP = 2;

interface Tapped {
  meters: number;
  /** Set when a named place was tapped, not just the line. */
  name?: string;
  /** The tap could have meant several places. This is only the nearest. */
  isUnclear?: boolean;
}

/**
 * The place on the trail that was tapped, or null when the tap was too far from it.
 * `other` is the end already chosen: it decides between two passes of the same spot.
 */
export function findTapped(line: LinePoint[], places: TrailPoint[], tap: LngLat, zoom: number, other: number | null): Tapped | null {
  const perDegree = (WORLD_PX * 2 ** zoom) / 360;
  const stretch = 1 / Math.cos((tap[1] * Math.PI) / 180);
  const toPixels = ([lon, lat]: LngLat | LinePoint) => [(lon - tap[0]) * perDegree, (lat - tap[1]) * perDegree * stretch];

  const near = places
    .map((place) => ({ place, away: Math.hypot(...toPixels(coordinateAt(line, place.distance_m))) }))
    .filter(({ away }) => away <= PLACE_REACH)
    .sort((a, b) => a.away - b.away);
  if (near.length > 0) {
    const [{ place }] = near;
    const isClear = near.every((other) => Math.abs(other.place.distance_m - place.distance_m) <= SAME_PLACE_M);
    return isClear ? { meters: place.distance_m, name: place.name } : { meters: place.distance_m, isUnclear: true };
  }

  const segments = line.slice(1).map((to, i) => {
    const from = line[i];
    const [ax, ay] = toPixels(from);
    const [bx, by] = toPixels(to);
    const squared = (bx - ax) ** 2 + (by - ay) ** 2;
    const share = squared === 0 ? 0 : clamp(-(ax * (bx - ax) + ay * (by - ay)) / squared, 0, 1);
    return { away: Math.hypot(ax + share * (bx - ax), ay + share * (by - ay)), meters: from[2] + share * (to[2] - from[2]) };
  });
  const nearest = segments.reduce((least, { away }) => Math.min(least, away), Infinity);
  if (nearest > LINE_REACH) return null;

  const passes = segments.filter(({ away }) => away <= nearest + SAME_SPOT);
  const cost = (pass: (typeof segments)[number]) => {
    if (other === null) return pass.away;
    const length = Math.abs(pass.meters - other);
    return length < 1 ? Infinity : length;
  };
  const { meters } = passes.reduce((best, pass) => (cost(pass) < cost(best) ? pass : best));
  const underFinger = (PLACE_REACH * EQUATOR_M) / (WORLD_PX * 2 ** zoom * stretch);
  return underFinger > CLEAR_M ? { meters, isUnclear: true } : { meters };
}

/** Which pin was tapped, or null when the tap was on none. */
export function tappedPin(pins: LngLat[], tap: LngLat, zoom: number): number | null {
  const perDegree = (WORLD_PX * 2 ** zoom) / 360;
  const stretch = 1 / Math.cos((tap[1] * Math.PI) / 180);
  let found: number | null = null;
  let nearest = PLACE_REACH;
  pins.forEach(([lon, lat], i) => {
    const away = Math.hypot((lon - tap[0]) * perDegree, (lat - tap[1]) * perDegree * stretch);
    if (away <= nearest) [found, nearest] = [i, away];
  });
  return found;
}

export function coordinateAt(line: LinePoint[], meters: number): LngLat {
  // The first point at or past the distance
  let low = 0;
  let high = line.length - 1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (line[middle][2] < meters) low = middle + 1;
    else high = middle;
  }
  const to = line[low];
  const from = line[Math.max(low - 1, 0)];
  const share = to[2] === from[2] ? 1 : clamp((meters - from[2]) / (to[2] - from[2]), 0, 1);
  return [from[0] + share * (to[0] - from[0]), from[1] + share * (to[1] - from[1])];
}

/** The places on screen, in the order of the trail. */
export function placesIn(view: Bounds, line: LinePoint[], places: TrailPoint[]): TrailPoint[] {
  const [west, south, east, north] = view;
  return places.filter((place) => {
    const [lon, lat] = coordinateAt(line, place.distance_m);
    return lon >= west && lon <= east && lat >= south && lat <= north;
  });
}

function between(line: LinePoint[], a: number, b: number): LinePoint[] {
  const [start, end] = [Math.min(a, b), Math.max(a, b)];
  return [[...coordinateAt(line, start), start], ...line.filter(([, , at]) => at > start && at < end), [...coordinateAt(line, end), end]];
}

/** The line to draw. A recording that was paused jumps without covering any distance, so it breaks there. */
function drawn(line: LinePoint[], smooth?: boolean): GeoJSON.Geometry {
  const pieces: LngLat[][] = [[]];
  line.forEach(([lon, lat, at], i) => {
    const from = line[i - 1];
    if (from && from[2] === at && Math.hypot(lon - from[0], lat - from[1]) > JUMP_DEGREES) pieces.push([]);
    pieces[pieces.length - 1].push([lon, lat]);
  });
  const lines = pieces.filter((piece) => piece.length > 1).map((piece) => (smooth ? rounded(rounded(piece)) : piece));
  return lines.length > 1 ? { type: 'MultiLineString', coordinates: lines } : { type: 'LineString', coordinates: lines[0] ?? pieces[0] };
}

/** Cuts each corner a quarter of the way along both sides. The two ends stay where they are. */
function rounded(piece: LngLat[]): LngLat[] {
  const along = ([ax, ay]: LngLat, [bx, by]: LngLat, share: number): LngLat => [ax + share * (bx - ax), ay + share * (by - ay)];
  const cut = piece.slice(1).flatMap((to, i) => [along(piece[i], to, 0.25), along(piece[i], to, 0.75)]);
  return [piece[0], ...cut.slice(1, -1), piece[piece.length - 1]];
}

/** The smallest box with all of these places in it. */
export function boundsAround(places: LngLat[]): Bounds {
  const lngs = places.map(([lng]) => lng);
  const lats = places.map(([, lat]) => lat);
  return [Math.min(...lngs), Math.min(...lats), Math.max(...lngs), Math.max(...lats)];
}

/** About 10 km, in degrees. */
const ROUGH = 0.1;
const roughly = (degrees: number) => Math.round(degrees / ROUGH) * ROUGH;

/** Some 40 km each way from about where someone is, since the server gets the area on the map. */
export function areaAround([lng, lat]: LngLat): Bounds {
  const [x, y] = [roughly(lng), roughly(lat)];
  const high = 0.35;
  const wide = high / Math.max(Math.cos((y * Math.PI) / 180), 0.2);
  return [x - wide, y - high, x + wide, y + high];
}

/** Lowercase and without accents. */
const plain = (text: string) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/**
 * The results the map moves to: those with every word typed in their name or place, as a
 * loose match can be a continent away. All of them when none has.
 */
export function closestResults<T extends { name: string; area?: string | null; region?: string | null }>(results: T[], query: string): T[] {
  const words = plain(query).split(/\s+/).filter(Boolean);
  const exact = results.filter(({ name, area, region }) => {
    const text = plain([name, area, region].join(' '));
    return words.every((word) => text.includes(word));
  });
  return exact.length ? exact : results;
}

/** What the map should show first: the chosen stretch if there is one, else the whole trail. */
export function boundsOf(line: LinePoint[], start: number | null, end: number | null, routes?: MapRoute[]): Bounds {
  const shown = routes?.length ? routes.flatMap((route) => route.line) : start !== null && end !== null ? between(line, start, end) : line;
  return shown.reduce<Bounds>(
    ([west, south, east, north], [lon, lat]) => [Math.min(west, lon), Math.min(south, lat), Math.max(east, lon), Math.max(north, lat)],
    [Infinity, Infinity, -Infinity, -Infinity]
  );
}

/** Everything drawn over the map. The layers in mapStyle.ts tell the parts apart by `role`. */
export function trailFeatures({ line, places, start, end, routes, smooth, spot, pins }: Pick<TrailMapProps, 'line' | 'places' | 'start' | 'end' | 'routes' | 'smooth' | 'spot' | 'pins'>): GeoJSON.FeatureCollection {
  const feature = (geometry: GeoJSON.Geometry, properties: object): GeoJSON.Feature => ({ type: 'Feature', geometry, properties });
  const pointAt = (meters: number, properties: object) => feature({ type: 'Point', coordinates: coordinateAt(line, meters) }, properties);
  const rank = ({ kind }: TrailPoint) => (NAMED_FIRST.includes(kind) ? NAMED_FIRST.indexOf(kind) : NAMED_FIRST.length);
  const features = [
    feature(drawn(line, smooth), { role: 'trail' }),
    ...places.map((place) => pointAt(place.distance_m, { role: 'place', name: place.name, rank: rank(place) })),
  ];
  if (routes?.length) {
    // What they share stays plain, and each one's own way there is coloured
    const shared = routes.map(({ line: route, own }) => feature(drawn(between(route, own, route[route.length - 1][2])), { role: 'trail' }));
    const ways = routes.flatMap(({ line: route, own, color }) => [
      feature(drawn(between(route, 0, own)), { role: 'route', color }),
      feature({ type: 'Point', coordinates: coordinateAt(route, 0) }, { role: 'route-start', color }),
    ]);
    const last = routes[0].line;
    const finish = feature({ type: 'Point', coordinates: coordinateAt(last, last[last.length - 1][2]) }, { role: 'end' });
    return { type: 'FeatureCollection', features: [...shared, ...ways, finish] };
  }
  if (start !== null && end !== null) features.push(feature(drawn(between(line, start, end), smooth), { role: 'part' }));
  if (start !== null) features.push(pointAt(start, { role: 'start' }));
  if (end !== null) features.push(pointAt(end, { role: 'end' }));
  if (spot != null) features.push(pointAt(spot, { role: 'spot' }));
  pins?.forEach((pin) => features.push(feature({ type: 'Point', coordinates: pin }, { role: 'photo' })));
  return { type: 'FeatureCollection', features };
}

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);
