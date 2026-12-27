/**
 * What a small photo is kept on the phone as. Its address is signed again every day, so it is kept
 * by which picture it is. No native imports, so it can be tested in plain Node.
 */

/** Null for what isn't kept: whole photos, and anything that isn't a hiker's. */
export function keptPhotoName(address: string): string | null {
  const match = /\/api\/v1\/(photos|avatars)\/([0-9a-f-]+)\?(.*)$/i.exec(address);
  if (!match) return null;
  const [, kind, id, query] = match;
  const params = new URLSearchParams(query);
  if (kind === 'photos') return params.get('size') === 'preview' ? `photo-${id}.jpg` : null;
  // A new picture has a new time, so the old one isn't shown for it
  return `avatar-${id}-${Number(params.get('v')) || 0}.jpg`;
}
