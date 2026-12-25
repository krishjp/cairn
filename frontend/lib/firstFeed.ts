/** The feed as the intro loaded it, so the first page after it has something to show. */

import type { ApiOptions } from './api';

export interface Feed {
  activities: any[];
  show_scores: boolean;
  hikes_until_scores: number;
}

/** One that came after the intro had given up on it is no use later. */
const MAX_AGE_MS = 10_000;

let loaded: { userId: string; feed: Feed; at: number } | null = null;

export async function loadFirstFeed(userId: string, api: (path: string, options?: Omit<ApiOptions, 'token'>) => Promise<Feed>): Promise<void> {
  const feed = await api('/strava/feed');
  loaded = { userId, feed, at: Date.now() };
}

/** Only once, since it gets old, and only for the person it was loaded for. */
export function takeFirstFeed(userId?: string): Feed | null {
  const isCurrent = loaded?.userId === userId && Date.now() - (loaded?.at ?? 0) < MAX_AGE_MS;
  const feed = isCurrent ? (loaded?.feed ?? null) : null;
  loaded = null;
  return feed;
}
