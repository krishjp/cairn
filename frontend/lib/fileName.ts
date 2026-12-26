/** A trail's name, made safe to call a file. */
export const gpxFileName = (name: string) => `${name.replace(/[^\p{L}\p{N} ._-]+/gu, ' ').trim().slice(0, 80) || 'trail'}.gpx`;
