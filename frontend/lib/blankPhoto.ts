/**
 * The satellite photos stop at the US border. From zoom 9 to 12 the server paints what is
 * beyond it white; closer up it is see-through already, and further out it has a photo.
 */
const PAINTED_FROM = 9;
const PAINTED_TO = 12;
const ALMOST_WHITE = 250;
/** JPEG leaves specks on the photo's side of the white, so this many pixels go too. */
const SPECKS = 4;
/** Glaciers in Alaska are white from edge to edge too, but never every pixel of them. */
const GLACIERS_NORTH_OF = 50;
const PURE = 0.999;

/** The zoom and row in the address of a tile, which ends in /{z}/{y}/{x}. */
const placeOf = (url: string) => {
  const [z, y] = url.split('/').slice(-3).map(Number);
  return { z, y };
};

export const mayBePainted = (url: string) => {
  const { z } = placeOf(url);
  return z >= PAINTED_FROM && z <= PAINTED_TO;
};

/** The latitude of a tile's top edge. */
const topOf = (url: string) => {
  const { z, y } = placeOf(url);
  return (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / 2 ** z))) * 180) / Math.PI;
};

/**
 * Makes the painted part of a photo see-through, in place: white that reaches the photo's
 * edge, and a little around it. Whether anything changed.
 */
export function clearPainted(pixels: Uint8ClampedArray, width: number, height: number, url: string): boolean {
  const whiteness = (at: number) => Math.min(pixels[at * 4], pixels[at * 4 + 1], pixels[at * 4 + 2]);
  const seen = new Uint8Array(width * height);
  const found: number[] = [];
  let least = ALMOST_WHITE;
  const look = (at: number) => {
    if (seen[at] || whiteness(at) < least) return;
    seen[at] = 1;
    found.push(at);
  };
  for (let x = 0; x < width; x++) {
    look(x);
    look((height - 1) * width + x);
  }
  for (let y = 0; y < height; y++) {
    look(y * width);
    look(y * width + width - 1);
  }
  const lookAround = (at: number) => {
    const x = at % width;
    if (x > 0) look(at - 1);
    if (x < width - 1) look(at + 1);
    if (at >= width) look(at - width);
    if (at < width * (height - 1)) look(at + width);
  };
  // `found` grows while it is read
  for (let next = 0; next < found.length; next++) lookAround(found[next]);
  if (!found.length) return false;
  if (topOf(url) > GLACIERS_NORTH_OF && found.filter((at) => whiteness(at) === 255).length < PURE * found.length) return false;
  least = 0;
  for (let step = 0, from = 0; step < SPECKS; step++) {
    const to = found.length;
    for (let next = from; next < to; next++) lookAround(found[next]);
    from = to;
  }
  for (const at of found) pixels[at * 4 + 3] = 0;
  return true;
}
