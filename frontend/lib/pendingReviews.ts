/**
 * Reviews written without a connection, and what to do with each once there is one. A review
 * never replaces a newer one by itself: if the hike's review changed somewhere else
 * meanwhile, the hiker picks which to keep.
 */

/** A hike's review as the server had it, to tell whether it has changed since. */
export interface Version {
  text: string | null;
  at: string | null;
}

export interface PendingReview {
  id: string;
  userId: string;
  /** The hike, once the server has it. */
  activityId?: string;
  /** The recording it is of, until that has been sent. */
  sessionId?: number;
  trailName: string | null;
  /** The level picked. Without one, only the words and who sees them change. */
  bucket?: number;
  comment: string;
  isPrivate: boolean;
  /** The review it was written over. Left out if that wasn't known. */
  base?: Version;
  /** Sending was started, so the server may have it even though no answer came. */
  wasTried?: boolean;
  /** It is on the server, and its trail has comparisons to ask about. */
  sentRouteId?: number;
  /** What the server has instead, for the hiker to choose between the two. */
  theirs?: Version;
  /** Why the server refused it. */
  error?: string;
}

/** What `/activities/{id}` says of a hike, as far as is needed here. */
export interface HikeNow {
  trail: { id: number; name: string };
  is_reviewed: boolean;
  review: string | null;
  reviewed_at: string | null;
}

/** No answer at all, or one from what stands in front of a server that is down. */
export const isNoAnswer = (status: number) => status === 0 || (status >= 502 && status <= 504) || (status >= 520 && status <= 530);

export const versionOf = (hike: HikeNow): Version => (hike.is_reviewed ? { text: hike.review, at: hike.reviewed_at } : { text: null, at: null });

const words = (text: string | null) => text?.trim() || null;

/** Whether sending would overwrite something the hiker hasn't seen. */
export function isOvertaken(pending: PendingReview, now: Version): boolean {
  // An answer that got lost: what is there is what was sent
  if (pending.wasTried && words(now.text) === words(pending.comment) && now.at !== null) return false;
  if (!pending.base) return now.at !== null && words(now.text) !== words(pending.comment);
  return now.at !== pending.base.at || words(now.text) !== words(pending.base.text);
}

/** Whether it can be sent now, rather than waiting for the hiker or for its recording. */
export const isWaiting = (pending: PendingReview) => !!pending.activityId && !pending.sentRouteId && !pending.theirs && !pending.error;

type Request = (path: string, options?: { fresh?: boolean; method?: 'POST' | 'PUT'; query?: Record<string, string | number | boolean>; body?: unknown }) => Promise<any>;

/**
 * Sends one. Returns it as it now stands, or null once there is nothing left to do with it.
 * Throws what the request threw, for the caller to tell whether to try again.
 */
export async function sendReview(pending: PendingReview, request: Request, keep: (tried: PendingReview) => void): Promise<PendingReview | null> {
  let hike: HikeNow;
  try {
    // The server's own: a copy kept on the phone could hide a newer review, which would then be replaced
    hike = await request(`/activities/${pending.activityId}`, { fresh: true });
  } catch (e: any) {
    if (e?.status !== 404) throw e;
    // A hike that matched no trail has no page yet, only the list of trails it went along.
    // It waits for the hiker to say which it was. A hike that is gone has neither
    await request(`/activities/${pending.activityId}/trails`, { fresh: true });
    return pending;
  }
  const now = versionOf(hike);
  const named = { ...pending, trailName: hike.trail.name };
  if (isOvertaken(pending, now)) return { ...named, theirs: now };
  const tried = { ...named, wasTried: true };
  keep(tried);
  const body = { public_comment: pending.comment, is_private: pending.isPrivate };
  if (pending.bucket === undefined) {
    await request(`/ranking/comment/${hike.trail.id}`, { method: 'PUT', query: { activity_id: pending.activityId! }, body });
    return null;
  }
  await request('/ranking/initialize-with-bucket', {
    method: 'POST',
    query: { route_id: hike.trail.id, bucket: pending.bucket, activity_id: pending.activityId!, update: true },
    body,
  });
  return { ...tried, sentRouteId: hike.trail.id };
}
