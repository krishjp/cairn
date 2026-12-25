import { AppState, Platform } from 'react-native';
import * as Battery from 'expo-battery';
import * as Location from 'expo-location';
import * as SQLite from 'expo-sqlite';
import * as TaskManager from 'expo-task-manager';
import { Batcher } from './batcher';
import { type PresetId, taskOptions } from './presets';
import { type BatterySample, type Session, Store } from './store';
import { ASK_AFTER_MS } from './summary';

export const LOCATION_TASK = 'cairn-hike-recorder';

const BATTERY_LOG_MS = 60_000;
/** Fixes still arriving this soon after a pause are the ones that were held back from before it. */
const PAUSE_DRAIN_MS = 15_000;
/** A gap this long in a preset that lets iOS pause updates may mean that it did. */
const PAUSE_GAP_MS = 3 * 60_000;

let openStore: Store | null = null;
export function getStore(): Store {
  openStore ??= new Store(SQLite.openDatabaseSync('recorder.db'));
  return openStore;
}

/** The recording this run of the app is collecting. Null after a crash until it is taken up again. */
type Live = {
  sessionId: number;
  batcher: Batcher;
  lastBatteryLog: number;
  lastPointAt: number | null;
  /** The track segment its points belong to. */
  segment: number;
  /** When collecting started or last resumed. */
  since: number;
  /** Fixes older than this are cached ones from before a pause. */
  notBefore: number;
  /** Why the latest write failed; null once one succeeds. */
  writeError: string | null;
};
let live: Live | null = null;
let runs = 0;

export const liveSessionId = () => live?.sessionId ?? null;
export const liveSince = () => live?.since ?? 0;
/** How many times the OS has delivered locations since the app started. */
export const deliveryCount = () => runs;

/** What the live recording has failed to save, or null when all is well. */
export function saveProblem() {
  if (!live || (live.writeError === null && live.batcher.dropped === 0)) return null;
  return {
    error: live.writeError,
    unsaved: live.writeError === null ? 0 : live.batcher.unsaved,
    dropped: live.batcher.dropped,
  };
}

/**
 * Run a write, keeping its failure for the screen instead of letting it stop the recording.
 * A full disk is the likely cause, so the failure is only held in memory.
 */
function attempt(write: () => void): boolean {
  try {
    write();
    return true;
  } catch (e: any) {
    console.error('Could not save the recording:', e);
    if (live) live.writeError = String(e?.message ?? e);
    return false;
  }
}

export function goLive(sessionId: number, segment = 0) {
  const now = Date.now();
  const current: Live = {
    sessionId,
    batcher: new Batcher((points, wakeups) => {
      getStore().append(sessionId, points, wakeups);
      current.writeError = null;
    }, now),
    lastBatteryLog: now,
    lastPointAt: null,
    segment,
    since: now,
    notBefore: 0,
    writeError: null,
  };
  live = current;
}

/** Write out the buffered points. False if they couldn't be saved; they are kept to try again. */
export function flushLive() {
  return attempt(() => live?.batcher.flush(Date.now()));
}

export function endLive() {
  flushLive();
  live = null;
}

/** Start a new segment and collect into it, so nothing is drawn or counted across what came before. */
export function takeUp(session: Session, { notBefore = 0 } = {}) {
  // Points still waiting to be saved carry their own segment, so they stay in it
  if (live?.sessionId !== session.id) goLive(session.id, session.segment);
  const current = live!;
  attempt(() => getStore().newSegment(session.id));
  current.segment = session.segment + 1;
  current.since = Date.now();
  current.notBefore = notBefore;
  current.lastPointAt = null;
}

// The system may close an app that has left the screen without warning, so save what is buffered.
// This is an event, not a timer: it wakes nothing up.
AppState.addEventListener('change', (state) => {
  if (state === 'background') flushLive();
});

export async function logBattery(sessionId: number, event: BatterySample['event']) {
  const [level, state, lowPower] = await Promise.all([
    Battery.getBatteryLevelAsync().catch(() => -1),
    Battery.getBatteryStateAsync().catch(() => null),
    Battery.isLowPowerModeEnabledAsync().catch(() => null),
  ]);
  getStore().logBattery(sessionId, {
    t: Date.now(),
    level: level < 0 ? null : level, // -1 means the OS doesn't know
    state,
    lowPower,
    appState: AppState.currentState ?? 'unknown',
    event,
  });
}

/** A shorter stretch than this isn't worth telling anyone about. */
const NOTABLE_GAP_MS = 60_000;

/** Take up a recording that an earlier run of the app left unfinished. */
export async function adopt(session: Session) {
  const from = getStore().get(session.id)?.lastPointAt ?? session.startedAt;
  takeUp(session);
  const to = Date.now();
  if (to - from >= NOTABLE_GAP_MS) attempt(() => getStore().noteGap(session.id, from, to));
  await logBattery(session.id, 'resume').catch((e) => console.error('Could not log the battery:', e));
}

TaskManager.defineTask<{ locations: Location.LocationObject[] }>(LOCATION_TASK, async ({ data, error }) => {
  runs += 1;
  const store = getStore();
  const session = store.active();
  // A pause stops location updates. Until it has, only the fixes held from before it are wanted.
  const isDraining =
    session !== null && session.pausedAt !== null && live?.sessionId === session.id && Date.now() - session.pausedAt < PAUSE_DRAIN_MS;
  if (!session || (session.pausedAt !== null && !isDraining)) {
    await Location.stopLocationUpdatesAsync(LOCATION_TASK).catch(() => {});
    return;
  }

  if (live?.sessionId !== session.id) {
    // The app was restarted mid-hike. If that was long ago, leave it to the hiker to decide.
    const lastSeen = store.get(session.id)?.lastPointAt ?? session.startedAt;
    if (Date.now() - lastSeen > ASK_AFTER_MS) {
      await Location.stopLocationUpdatesAsync(LOCATION_TASK).catch(() => {});
      return;
    }
    await adopt(session);
    if (Platform.OS === 'android' && AppState.currentState === 'active') {
      // The foreground service died with the old process, and can only be started from the foreground.
      await Location.startLocationUpdatesAsync(LOCATION_TASK, taskOptions(session.preset as PresetId, Platform.OS));
    }
  }
  const current = live;
  if (!current) return;

  if (error) {
    attempt(() => store.setError(session.id, `${new Date().toISOString()} ${error.message}`));
    return;
  }

  const points = (data?.locations ?? [])
    .map(({ timestamp, coords }) => ({
      t: Math.round(timestamp),
      lat: coords.latitude,
      lon: coords.longitude,
      ele: coords.altitude,
      acc: coords.accuracy,
    }))
    // iOS can open with a cached fix from before the start.
    .filter((p) => p.t >= Math.max(session.startedAt, current.notBefore))
    .filter((p) => session.pausedAt === null || p.t <= session.pausedAt + PAUSE_DRAIN_MS)
    .map((p) => ({ ...p, segment: current.segment }));
  const now = Date.now();
  attempt(() => current.batcher.add(points, now));
  if (session.pausedAt !== null) return;

  // Locations are the only thing that wakes the app, so the battery log rides along with them.
  if (now - current.lastBatteryLog >= BATTERY_LOG_MS) {
    current.lastBatteryLog = now;
    flushLive();
    await logBattery(session.id, 'sample').catch((e) => console.error('Could not log the battery:', e));
  }

  if (points.length > 0) {
    const options = taskOptions(session.preset as PresetId, Platform.OS);
    const times = [current.lastPointAt ?? points[0].t, ...points.map((p) => p.t)];
    const hasGap = times.some((t, i) => i > 0 && t - times[i - 1] > PAUSE_GAP_MS);
    current.lastPointAt = points[points.length - 1].t;
    if (Platform.OS === 'ios' && options.pausesUpdatesAutomatically && hasGap) {
      // Once iOS has paused updates it doesn't restart them. expo-location also listens for large
      // moves (hundreds of metres), which is what brings us here, so ask for updates again.
      await Location.startLocationUpdatesAsync(LOCATION_TASK, options);
    }
  }
});
