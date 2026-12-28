/**
 * Which answers are kept on the phone, to show when Ometto can't be reached: what a hiker has already
 * seen of their rankings, friends and trails. Searches, admin pages and exports are not.
 */

import type { ApiOptions } from './api';

const KEPT = [
  /^\/strava\/(feed|ignored)$/,
  /^\/ranking\/personal-leaderboard$/,
  /^\/ranking\/route\/\d+$/,
  /^\/routes\/\d+\/sections$/,
  /^\/users\/(friends|requests)$/,
  /^\/activities\/[\w-]+(\/trails)?$/,
];

/** The name an answer is kept under, or null for one that isn't kept. */
export function keptName(path: string, options: Omit<ApiOptions, 'token'> = {}): string | null {
  const { method = 'GET', query = {}, asText, fresh } = options;
  if (method !== 'GET' || asText || fresh || !KEPT.some((pattern) => pattern.test(path))) return null;
  // Of the feed, only the newest posts: older ones are for scrolling back with a connection
  if (path === '/strava/feed' && query.offset) return null;
  const params = Object.keys(query)
    .sort()
    .filter((key) => query[key] !== null && query[key] !== undefined)
    .map((key) => `${key}=${query[key]}`);
  return [path.slice(1), ...params].join('_').replace(/[^\w=-]+/g, '-');
}

/** No answer at all, or one from what stands in front of a server that is down. */
export const isUnreachable = (status: number) => status === 0 || (status >= 502 && status <= 504) || (status >= 520 && status <= 530);

/** Set while something on screen may be a kept answer, so it is loaded again once Ometto is back. */
let isStale = false;
export const showedKept = () => {
  isStale = true;
};
export const gotFresh = () => {
  isStale = false;
};
export const mayBeStale = () => isStale;
