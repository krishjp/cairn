import maplibregl from 'maplibre-gl';

/**
 * The activity layer. OpenStreetMap draws the GPS tracks people have shared with it as
 * thin lines on tiles. Where many went, the lines fill the space beside each other, so how
 * much of the ground around a spot they cover says how busy it is.
 */
const TRACES = 'https://gps.tile.openstreetmap.org/lines/';
const PROTOCOL = 'activity';
export const ACTIVITY_TILES = `${PROTOCOL}://{z}/{x}/{y}`;
export const ACTIVITY_MAX_ZOOM = 15;

/** How far around a pixel is counted. */
const REACH = 3;
/** The share of it that has to be covered for the brightest colour: a lone track covers about a seventh. */
const BUSIEST = 0.6;
/** From a lone track, in dark forest green, to a crowd, in the logo's: share of the busiest, then red, green, blue and opacity. */
const RAMP = [
  [0, 27, 62, 32, 0],
  [0.1, 27, 62, 32, 170],
  [0.4, 38, 98, 44, 220],
  [0.75, 52, 132, 58, 240],
  [1, 67, 160, 71, 255], // Colors.primary
];

function colorOf(busy: number): number[] {
  const at = Math.max(1, RAMP.findIndex(([from]) => from >= busy));
  const [low, high] = [RAMP[at - 1], RAMP[at]];
  const share = (busy - low[0]) / (high[0] - low[0]);
  return [1, 2, 3, 4].map((i) => low[i] + share * (high[i] - low[i]));
}
const COLORS = Array.from({ length: 256 }, (_, i) => colorOf(i / 255));

/** Sums of `values` over a window along each row, with the result turned on its side. */
function summed(values: Float32Array, size: number): Float32Array {
  const out = new Float32Array(values.length);
  for (let y = 0; y < size; y++) {
    let sum = 0;
    for (let x = -REACH; x < size; x++) {
      if (x + REACH < size) sum += values[y * size + x + REACH];
      if (x - REACH > 0) sum -= values[y * size + x - REACH - 1];
      if (x < 0) continue;
      // Beyond the tile's edge isn't known, so it is left out rather than taken as empty
      const known = Math.min(size - 1, x + REACH) - Math.max(0, x - REACH) + 1;
      out[x * size + y] = sum / known;
    }
  }
  return out;
}

/** Colours a tile's pixels by how much of the ground around each has tracks. */
export function colorByActivity(pixels: Uint8ClampedArray, size: number): void {
  const covered = new Float32Array(size * size);
  for (let i = 0; i < covered.length; i++) covered[i] = pixels[4 * i + 3] / 255;
  const share = summed(summed(covered, size), size);
  for (let i = 0; i < share.length; i++) {
    pixels.set(COLORS[Math.round(Math.min(1, share[i] / BUSIEST) * 255)], 4 * i);
  }
}

async function activityTile({ url }: maplibregl.RequestParameters, { signal }: AbortController) {
  const response = await fetch(`${TRACES}${url.slice(PROTOCOL.length + 3)}.png`, {
    signal,
    // The site sends no address anywhere else, but OpenStreetMap wants to know who asks
    referrerPolicy: 'origin',
  });
  if (!response.ok) throw new Error(`No traces: ${response.status}`);
  const image = await createImageBitmap(await response.blob());
  const canvas = new OffscreenCanvas(image.width, image.height);
  const context = canvas.getContext('2d', { willReadFrequently: true })!;
  context.drawImage(image, 0, 0);
  const picture = context.getImageData(0, 0, image.width, image.height);
  colorByActivity(picture.data, image.width);
  return { data: await createImageBitmap(picture) };
}

/** Has to be called before a map uses ACTIVITY_TILES. */
export const addActivity = () => maplibregl.addProtocol(PROTOCOL, activityTile);
