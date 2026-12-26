/**
 * Which rectangles of map to save for a trail. OpenFreeMap allows an app to save up to
 * 3,000 tiles and 50 MB at a time, each one started by the hiker, so a long trail is
 * saved in parts.
 */

/** [west, south, east, north] */
export type Bounds = [number, number, number, number];

/** How far around the trail, for side paths, roads out and landmarks. */
export const MARGIN_KM = 3;
export const MIN_ZOOM = 8;
export const MAX_ZOOM = 14;
/** The hill shading is coarser: its tiles are by far the largest. */
export const HILLS_MAX_ZOOM = 12;

const MAX_TILES = 3000;
/** Below the 50 MB allowed, to leave room for the lettering and for a guess that is low. */
const MAX_MB = 35;
/** Measured on saved trails: hills 128 kB a tile, map 5 kB, with room for busier places. */
const MAP_TILE_MB = 0.015;
const HILLS_TILE_MB = 0.13;

const column = (lon: number, z: number) => Math.floor(((lon + 180) / 360) * 2 ** z);
const row = (lat: number, z: number) => Math.floor(((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z);

function tilesAt([west, south, east, north]: Bounds, z: number) {
  return (column(east, z) - column(west, z) + 1) * (row(south, z) - row(north, z) + 1);
}

/** How large saving a rectangle would be, roughly. */
export function sizeOf(bounds: Bounds) {
  let map = 0;
  let hills = 0;
  for (let z = MIN_ZOOM; z <= MAX_ZOOM; z++) map += tilesAt(bounds, z);
  for (let z = MIN_ZOOM; z <= HILLS_MAX_ZOOM; z++) hills += tilesAt(bounds, z);
  return { tiles: map + hills, mb: map * MAP_TILE_MB + hills * HILLS_TILE_MB };
}

function around(lon: number, lat: number): Bounds {
  const dy = MARGIN_KM / 111;
  const dx = dy / Math.cos((lat * Math.PI) / 180);
  return [lon - dx, lat - dy, lon + dx, lat + dy];
}

const join = (a: Bounds, b: Bounds): Bounds => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];

const fits = (bounds: Bounds) => {
  const { tiles, mb } = sizeOf(bounds);
  return tiles <= MAX_TILES && mb <= MAX_MB;
};

/** The rectangles that cover a trail, in the order it is walked. */
export function partsOf(line: readonly (readonly number[])[]): Bounds[] {
  const parts: Bounds[] = [];
  let part: Bounds | null = null;
  line.forEach(([lon, lat], i) => {
    // A long straight stretch has few points, so steps along it are filled in
    const [fromLon, fromLat] = i ? line[i - 1] : [lon, lat];
    const steps = Math.max(1, Math.ceil(Math.max(Math.abs(lon - fromLon), Math.abs(lat - fromLat)) / 0.01));
    for (let step = 1; step <= steps; step++) {
      const at = around(fromLon + ((lon - fromLon) * step) / steps, fromLat + ((lat - fromLat) * step) / steps);
      const grown: Bounds = part ? join(part, at) : at;
      if (part && !fits(grown)) {
        parts.push(part);
        part = at;
      } else {
        part = grown;
      }
    }
  });
  if (part) parts.push(part);
  return parts;
}
