/** Longitude and latitude from what a camera wrote into a photo, or undefined without them. */
export function spotOf(exif: Record<string, unknown> | null | undefined): [number, number] | undefined {
  const degrees = (value: unknown, ref: unknown, negative: string) => {
    if (typeof value !== 'number' || !Number.isFinite(value)) return undefined;
    // With a direction, the number is the distance that way. Without one, it has its own sign
    if (typeof ref !== 'string') return value;
    return ref === negative ? -Math.abs(value) : Math.abs(value);
  };
  const lon = degrees(exif?.GPSLongitude, exif?.GPSLongitudeRef, 'W');
  const lat = degrees(exif?.GPSLatitude, exif?.GPSLatitudeRef, 'S');
  return lon === undefined || lat === undefined ? undefined : [lon, lat];
}
