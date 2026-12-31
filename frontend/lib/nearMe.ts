import * as Location from 'expo-location';
import { areaAround, type Bounds } from './trailMap';

/** Where someone was a day ago is near enough. */
const MAX_AGE_MS = 24 * 60 * 60 * 1000;

/** The area around this device, or null when it can't or may not be known. Asks the first time. */
export async function areaNearMe(): Promise<Bounds | null> {
  try {
    if (!(await Location.requestForegroundPermissionsAsync()).granted) return null;
    const { coords } =
      (await Location.getLastKnownPositionAsync({ maxAge: MAX_AGE_MS })) ?? (await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Low }));
    return areaAround([coords.longitude, coords.latitude]);
  } catch {
    return null;
  }
}
