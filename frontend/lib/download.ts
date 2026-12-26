import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { gpxFileName } from './fileName';

/** Hands a JSON document to the hiker: on a phone, through the share sheet. */
export async function saveJson(name: string, data: unknown) {
  const file = new File(Paths.cache, name);
  file.create({ overwrite: true });
  file.write(JSON.stringify(data, null, 2));
  try {
    await Sharing.shareAsync(file.uri, { mimeType: 'application/json', UTI: 'public.json' });
  } finally {
    // It holds everything about the account, so no copy is left behind
    file.delete();
  }
}

/** Hands a GPX file to another app through the share sheet. */
export async function saveGpx(name: string, gpx: string) {
  const file = new File(Paths.cache, gpxFileName(name));
  file.create({ overwrite: true });
  file.write(gpx);
  await Sharing.shareAsync(file.uri, { mimeType: 'application/gpx+xml', UTI: 'com.topografix.gpx' });
}
