export function formatMiles(meters?: number | null): string {
  return meters ? `${(meters / 1609.34).toFixed(1)} mi` : '— mi';
}

export function formatDuration(seconds?: number | null): string {
  if (!seconds) return '—';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}
