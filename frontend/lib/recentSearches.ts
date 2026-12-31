/** What the phone offers to search again. A browser may be shared, so it keeps none: see pageCache.web.ts. */
export const RECENT_SEARCHES = 'recent-searches';
const MAX_KEPT = 6;

/** With this one first, and once. */
export function withSearch(recent: string[], query: string): string[] {
  const text = query.trim();
  return [text, ...recent.filter((each) => each.toLowerCase() !== text.toLowerCase())].slice(0, MAX_KEPT);
}
