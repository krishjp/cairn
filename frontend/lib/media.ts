import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { spotOf } from './photoSpot';

/** As large as the server keeps a photo, so nothing bigger is sent. */
const MAX_SIDE = 1600;

/** The server gives photo addresses without its own. */
export const mediaUrl = (path: string) => (path.startsWith('/') ? `${process.env.EXPO_PUBLIC_API_URL ?? ''}${path}` : path);

export interface Picked {
  uri: string;
  /** Where it was taken. Sent beside the picture, which itself carries no location. */
  at?: [number, number];
}

/**
 * Photos chosen from the library, shrunk and saved as JPEG. Empty when nothing was chosen.
 * With `square`, one photo that can be cropped first.
 */
export async function pickPhotos(limit: number, square = false): Promise<Picked[]> {
  const picked = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    allowsMultipleSelection: !square && limit > 1,
    selectionLimit: limit,
    allowsEditing: square,
    aspect: [1, 1],
    quality: 1,
    exif: !square,
  });
  if (picked.canceled) return [];
  const photos: Picked[] = [];
  for (const asset of picked.assets.slice(0, limit)) {
    const context = ImageManipulator.manipulate(asset.uri);
    if (Math.max(asset.width, asset.height) > MAX_SIDE) {
      context.resize(asset.width >= asset.height ? { width: MAX_SIDE } : { height: MAX_SIDE });
    }
    const image = await context.renderAsync();
    const { uri } = await image.saveAsync({ compress: 0.8, format: SaveFormat.JPEG });
    photos.push({ uri, at: square ? undefined : spotOf(asset.exif) });
  }
  return photos;
}
