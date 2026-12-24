import { AppState, Platform } from 'react-native';
import * as Battery from 'expo-battery';
import * as Location from 'expo-location';
import * as SQLite from 'expo-sqlite';
import * as TaskManager from 'expo-task-manager';
import { Batcher } from './batcher';
import { PresetId, taskOptions } from './presets';
import { BatterySample, Session, Store } from './store';

export const LOCATION_TASK = 'cairn-hike-recorder';

const BATTERY_LOG_MS = 60_000;
/** After a restart, carry on by ourselves only if the last point is this recent. */
const AUTO_RESUME_MS = 30 * 60_000;
/** A gap this long in a preset that lets iOS pause updates may mean that it did. */
const PAUSE_GAP_MS = 3 * 60_000;

let openStore: Store | null = null;
export function getStore(): Store {
  openStore ??= new Store(SQLite.openDatabaseSync('recorder.db'));
  return openStore;
}

/** The recording this run of the app is collecting. Null after a crash until it is taken up again. */
type Live = { sessionId: number; batcher: Batcher; lastBatteryLog: number; lastPointAt: number | null };
let live: Live | null = null;
let runs = 0;

export const liveSessionId = () => live?.sessionId ?? null;
/** How many times the OS has delivered locations since the app started. */
export const deliveryCount = () => runs;

export function goLive(sessionId: number) {
  const now = Date.now();
  live = {
    sessionId,
    batcher: new Batcher((points, wakeups) => getStore().append(sessionId, points, wakeups), now),
    lastBatteryLog: now,
    lastPointAt: null,
  };
}

export function flushLive() {
  live?.batcher.flush(Date.now());
}

export function endLive() {
  flushLive();
  live = null;
}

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

/** Take up a recording that an earlier run of the app left unfinished. */
export async function adopt(session: Session) {
  getStore().newSegment(session.id);
  goLive(session.id);
  await logBattery(session.id, 'resume');
}

TaskManager.defineTask<{ locations: Location.LocationObject[] }>(LOCATION_TASK, async ({ data, error }) => {
  runs += 1;
  const store = getStore();
  const session = store.active();
  if (!session) {
    await Location.stopLocationUpdatesAsync(LOCATION_TASK).catch(() => {});
    return;
  }

  if (live?.sessionId !== session.id) {
    // The app was restarted mid-hike. If that was long ago, leave it to the hiker to decide.
    const lastSeen = store.get(session.id)?.lastPointAt ?? session.startedAt;
    if (Date.now() - lastSeen > AUTO_RESUME_MS) {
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
    store.setError(session.id, `${new Date().toISOString()} ${error.message}`);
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
    .filter((p) => p.t >= session.startedAt);
  const now = Date.now();
  current.batcher.add(points, now);

  // Locations are the only thing that wakes the app, so the battery log rides along with them.
  if (now - current.lastBatteryLog >= BATTERY_LOG_MS) {
    current.lastBatteryLog = now;
    current.batcher.flush(now);
    await logBattery(session.id, 'sample');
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
