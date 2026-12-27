/** Keeps photos waiting to be uploaded on the phone, so they are still there after the app is closed. */

import { Directory, File, Paths } from 'expo-file-system';
import type { Upload } from './photoQueue';

const folder = () => new Directory(Paths.document, 'uploads');
const list = () => new File(folder(), 'queue.json');

export function readQueue(): Upload[] {
  try {
    return list().exists ? JSON.parse(list().textSync()) : [];
  } catch {
    return [];
  }
}

export function writeQueue(uploads: Upload[]) {
  try {
    folder().create({ intermediates: true, idempotent: true });
    list().create({ overwrite: true });
    list().write(JSON.stringify(uploads));
  } catch (e) {
    console.warn('Could not keep the photos to upload:', e);
  }
}

/** A copy that the system won't clear away, and its address. */
export function keepFile(uri: string, name: string): string {
  try {
    folder().create({ intermediates: true, idempotent: true });
    const copy = new File(folder(), `${name}.jpg`);
    new File(uri).copy(copy);
    return copy.uri;
  } catch (e) {
    console.warn('Could not copy a photo:', e);
    return uri;
  }
}

/** The app's own folder can move when it is updated, so the file is found again by its name. */
export const fileUri = (uri: string) => new File(folder(), uri.slice(uri.lastIndexOf('/') + 1)).uri;

export function dropFile(uri: string) {
  try {
    const file = new File(fileUri(uri));
    if (file.exists) file.delete();
  } catch (e) {
    console.warn('Could not remove an uploaded photo:', e);
  }
}

export async function formFile(uri: string): Promise<any> {
  return { uri: fileUri(uri), name: 'photo.jpg', type: 'image/jpeg' };
}
