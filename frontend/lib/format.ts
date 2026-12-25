import { METERS_PER_MILE } from './sections';

export function formatMiles(meters?: number | null): string {
  return meters ? `${(meters / METERS_PER_MILE).toFixed(1)} mi` : '— mi';
}

/** A position along a trail, e.g. "mile 3.2". Unlike a length, zero is a real answer here. */
export function formatMile(meters: number): string {
  return `mile ${(meters / METERS_PER_MILE).toFixed(1)}`;
}

/** Seconds from typed hours and minutes, or null if both are blank or zero. */
export function toSeconds(hours: string, minutes: string): number | null {
  return (Number(hours) * 60 + Number(minutes)) * 60 || null;
}

export function formatDuration(seconds?: number | null): string {
  if (!seconds) return '—';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}
