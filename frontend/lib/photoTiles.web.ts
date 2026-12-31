import maplibregl from 'maplibre-gl';
import { clearPainted, mayBePainted } from './blankPhoto';

const PROTOCOL = 'photo';

/** The address for the map to load `tiles` by, with nothing painted beyond the border. */
export const withoutPaint = (tiles: string) => tiles.replace(/^https/, PROTOCOL);

maplibregl.addProtocol(PROTOCOL, async ({ url }, { signal }) => {
  const address = url.replace(PROTOCOL, 'https');
  const response = await fetch(address, { signal });
  if (!response.ok) throw new maplibregl.AJAXError(response.status, response.statusText, address, new Blob());
  const kept = { cacheControl: response.headers.get('Cache-Control'), expires: response.headers.get('Expires') };
  const photo = await response.blob();
  if (!mayBePainted(address)) return { data: await photo.arrayBuffer(), ...kept };
  const image = await createImageBitmap(photo);
  const canvas = document.createElement('canvas');
  canvas.width = image.width;
  canvas.height = image.height;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  if (!context) return { data: image, ...kept };
  context.drawImage(image, 0, 0);
  const drawn = context.getImageData(0, 0, image.width, image.height);
  if (!clearPainted(drawn.data, image.width, image.height, address)) return { data: image, ...kept };
  image.close();
  return { data: await createImageBitmap(drawn), ...kept };
});
