/** Words and decisions about a recording. No native imports, so it can be tested in plain Node. */
import type { SessionSummary } from './store';

/** While recording, this long without a point is worth pointing out. */
export const QUIET_MS = 10 * 60_000;
/** A hike interrupted for longer than this is not carried on without asking. */
export const ASK_AFTER_MS = 12 * 60 * 60_000;

/** "45 sec", "12 min", "1 h 20 min" */
export function formatElapsed(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  if (seconds < 60) return `${seconds} sec`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export type RecordingState = 'recording' | 'paused' | 'interrupted';

/** Unfinished, not paused and not being collected by this run of the app means interrupted. */
export function recordingState(active: { id: number; pausedAt: number | null } | null, liveId: number | null): RecordingState | null {
  if (!active) return null;
  if (active.pausedAt !== null) return 'paused';
  return active.id === liveId ? 'recording' : 'interrupted';
}

/**
 * What opening the app should do about an unfinished recording. 'ensure': it is already being
 * collected, so only make sure locations are still coming. A paused one is left alone.
 */
export function resumeAction(
  session: Pick<SessionSummary, 'pausedAt' | 'lastPointAt' | 'startedAt'> | null,
  isLive: boolean,
  now: number
): 'none' | 'ensure' | 'resume' | 'ask' {
  if (!session || session.pausedAt !== null) return 'none';
  if (isLive) return 'ensure';
  return now - (session.lastPointAt ?? session.startedAt) > ASK_AFTER_MS ? 'ask' : 'resume';
}

export const clock = (t: number) => new Date(t).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
export const pointCount = (n: number) => `${n.toLocaleString('en-US')} ${n === 1 ? 'point' : 'points'}`;

/** Where nothing was saved because the app was closed, or null. */
export function gapText(session: Pick<SessionSummary, 'gapFrom' | 'gapTo'>): string | null {
  if (session.gapFrom === null || session.gapTo === null) return null;
  return `Nothing was saved from ${clock(session.gapFrom)} to ${clock(session.gapTo)}.`;
}

/**
 * What to tell the hiker about a recording, or null when there is nothing to say.
 * `since` is when this run of the app started collecting it, so a pause doesn't count as silence.
 */
export function statusText(session: SessionSummary, state: RecordingState | 'finished', now: number, since = 0): string | null {
  if (state === 'paused') {
    return `Paused for ${formatElapsed(now - (session.pausedAt ?? now))}. Nothing is being recorded until you resume.`;
  }
  if (state === 'interrupted') {
    const saved = session.lastPointAt
      ? `${pointCount(session.points)} saved, up to ${clock(session.lastPointAt)}.`
      : 'No points had been saved yet.';
    return `Nothing is being recorded right now. ${saved}`;
  }
  const gap = gapText(session);
  if (state === 'finished') return gap;
  const quiet = now - Math.max(session.lastPointAt ?? session.startedAt, since);
  if (quiet >= QUIET_MS) {
    return `No new points for ${formatElapsed(quiet)}. That is normal if you have stopped. If you are moving, check that Ometto can still use your location.`;
  }
  return gap;
}

export function saveProblemText(problem: { error: string | null; unsaved: number; dropped: number }, device = 'phone'): string {
  const lost = problem.dropped > 0 ? ` ${pointCount(problem.dropped)} from earlier could not be kept.` : '';
  if (problem.error === null) return `Saving works again.${lost}`;
  return `Can't save to this ${device}, which may be full. ${pointCount(problem.unsaved)} waiting in memory will be saved once there is space. Keep Ometto open until then.${lost}`;
}

/** Whether the phone's latest word, after the last saved point, was that it can't find itself. */
export function hasLostSignal({ lastError, lastPointAt }: Pick<SessionSummary, 'lastError' | 'lastPointAt'>): boolean {
  // Those errors start with the time; other notes are only for the battery test
  const at = Date.parse(lastError?.split(' ')[0] ?? '');
  return at > (lastPointAt ?? 0);
}
