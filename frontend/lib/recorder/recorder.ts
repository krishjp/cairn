import { Platform } from 'react-native';
import { DEVICE } from '../device';
import { Directory, File, Paths } from 'expo-file-system';
import * as Location from 'expo-location';
import * as Sharing from 'expo-sharing';
import { strToU8, zipSync } from 'fflate';
import { exportFiles } from './export';
import { type PresetId, taskOptions } from './presets';
import { resumeAction } from './summary';
import {
  LOCATION_TASK,
  adopt,
  deliveryCount,
  endLive,
  flushLive,
  getStore,
  goLive,
  liveSessionId,
  logBattery,
  takeUp,
} from './task';

/** Longest to wait, when pausing or finishing, for fixes the OS side is still holding. */
const DRAIN_MS = 5000;

const NO_LOCATION = `Ometto no longer has location access, so it is not recording. Your hike is saved. Allow precise location in the ${DEVICE} settings, then continue.`;
const TOO_OLD = 'This hike was interrupted more than 12 hours ago. Continue it, or finish it at the last saved point.';

let queue: Promise<unknown> = Promise.resolve();
/** Starting, pausing and stopping run one at a time, so two of them can't both start a recording. */
function serial<T>(action: () => Promise<T>): Promise<T> {
  const next = queue.then(action, action);
  queue = next.catch(() => {});
  return next;
}

let notice: string | null = null;
/** Why an unfinished recording is not being collected, when there is something to say. */
export const stalledReason = () => notice;

async function askForLocation() {
  const foreground = await Location.requestForegroundPermissionsAsync();
  if (!foreground.granted) throw new Error(`Ometto needs location access to record. You can allow it in the ${DEVICE} settings.`);
  if (foreground.android?.accuracy === 'coarse') {
    throw new Error(`Ometto only has approximate location. Allow precise location in the ${DEVICE} settings.`);
  }
  // On iOS, "Always" lets the system restart the app mid-hike. Recording with the screen locked
  // works without it. Android records through the foreground service and doesn't need it.
  if (Platform.OS !== 'ios') return 'not requested';
  return (await Location.requestBackgroundPermissionsAsync()).status;
}

const optionsFor = (preset: string) => taskOptions(preset as PresetId, Platform.OS);

async function stopUpdates() {
  if (await Location.hasStartedLocationUpdatesAsync(LOCATION_TASK).catch(() => false)) {
    await Location.stopLocationUpdatesAsync(LOCATION_TASK);
  }
}

async function logQuietly(sessionId: number, event: Parameters<typeof logBattery>[1]) {
  await logBattery(sessionId, event).catch((e) => console.error('Could not log the battery:', e));
}

/** `guide` is the trail to follow, as `guideText` wrote it. */
export const startRecording = (preset: PresetId, startPct: number | null, guide?: string) =>
  serial(async () => {
    const backgroundPermission = await askForLocation();
    const options = optionsFor(preset);
    const store = getStore();
    const id = store.start(
      preset,
      {
        options,
        backgroundPermission,
        os: Platform.OS,
        osVersion: String(Platform.Version),
        model: (Platform.constants as { Model?: string }).Model ?? null,
        // Debug builds run slower JS and talk to Metro, so their battery numbers don't count.
        debugBuild: __DEV__,
      },
      startPct,
      Date.now()
    );
    goLive(id);
    try {
      if (guide) store.setGuide(id, guide);
      await logBattery(id, 'start');
      await Location.startLocationUpdatesAsync(LOCATION_TASK, options);
      notice = null;
    } catch (e) {
      endLive();
      store.remove(id);
      throw e;
    }
  });

/** Stop collecting until resumed. Location updates are turned off completely. */
export const pauseRecording = () =>
  serial(async () => {
    const store = getStore();
    const session = store.active();
    if (!session || session.pausedAt !== null) return;
    // Saved first: if the app dies here, it must reopen paused
    store.setPaused(session.id, Date.now());
    const wasLive = liveSessionId() === session.id;
    if (wasLive) await drain(session.preset).catch((e) => note(session.id, `While pausing: ${e.message}`));
    await stopUpdates();
    if (!wasLive) return;
    const isSaved = flushLive();
    await logQuietly(session.id, 'pause');
    // Points that couldn't be saved stay in memory and are tried again
    if (isSaved) endLive();
  });

/** Carry on with a paused or interrupted recording, because the hiker asked. */
export const resumeRecording = () =>
  serial(async () => {
    const store = getStore();
    const session = store.active();
    if (!session) return;
    await askForLocation();
    const { pausedAt } = session;
    if (pausedAt !== null) {
      store.setPaused(session.id, null);
      // The phone may hand over a fix it cached during the break
      takeUp(store.active()!, { notBefore: Date.now() - 10_000 });
      await logQuietly(session.id, 'resume');
    } else if (liveSessionId() !== session.id) {
      await adopt(session);
    }
    try {
      await Location.startLocationUpdatesAsync(LOCATION_TASK, optionsFor(session.preset));
      notice = null;
    } catch (e) {
      if (pausedAt !== null) store.setPaused(session.id, pausedAt);
      endLive();
      throw e;
    }
  });

export type OpenResult = { kind: 'resumed'; gapFrom: number; gapTo: number } | { kind: 'ask' | 'blocked'; message: string } | null;

/**
 * Carry on by itself when the app is opened with a hike that was never finished or paused.
 * Asks for no permission: that needs the hiker to press something.
 * `launchedAt` picks out a gap that this run of the app has just found.
 */
export const resumeOnOpen = (launchedAt: number) =>
  serial(async (): Promise<OpenResult> => {
    const store = getStore();
    const active = store.active();
    const session = active && store.get(active.id);
    const action = resumeAction(session, session?.id === liveSessionId(), Date.now());
    if (!session || action === 'none') return null;
    if (action === 'ask') {
      notice = TOO_OLD;
      return { kind: 'ask', message: notice };
    }
    const permission = await Location.getForegroundPermissionsAsync();
    if (!permission.granted || permission.android?.accuracy === 'coarse') {
      await stopUpdates().catch(() => {});
      endLive();
      notice = NO_LOCATION;
      return { kind: 'blocked', message: notice };
    }
    try {
      if (liveSessionId() !== session.id) await adopt(session);
      // Also when the system restarted the app: Android's foreground service can only be started
      // from the foreground. Asking again while it is running changes nothing.
      await Location.startLocationUpdatesAsync(LOCATION_TASK, optionsFor(session.preset));
      notice = null;
    } catch (e: any) {
      endLive();
      notice = `Ometto couldn't carry on recording: ${e.message} Your hike is saved.`;
      return { kind: 'blocked', message: notice };
    }
    const { gapFrom, gapTo } = store.get(session.id)!;
    return gapFrom !== null && gapTo !== null && gapTo >= launchedAt ? { kind: 'resumed', gapFrom, gapTo } : null;
  });

/** Deferred fixes sit in native memory and are dropped on stop, so ask for them first. */
async function drain(preset: string) {
  const before = deliveryCount();
  await Location.startLocationUpdatesAsync(LOCATION_TASK, {
    ...optionsFor(preset),
    distanceInterval: 0,
    timeInterval: 1000,
    deferredUpdatesInterval: 0,
  });
  const deadline = Date.now() + DRAIN_MS;
  while (deliveryCount() === before && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

/** Thrown when finishing would lose points that storage won't take. The recording is left as it was. */
export class UnsavedPointsError extends Error {}

export const stopRecording = ({ discardUnsaved = false } = {}) =>
  serial(async () => {
    const store = getStore();
    const session = store.active();
    if (!session) return;
    const wasLive = liveSessionId() === session.id;
    const isPaused = session.pausedAt !== null;

    if (wasLive) {
      if (!isPaused) await drain(session.preset).catch((e) => note(session.id, `While stopping: ${e.message}`));
      if (!flushLive() && !discardUnsaved) {
        // Draining changed the options, so put the preset's back and keep going
        if (!isPaused) await Location.startLocationUpdatesAsync(LOCATION_TASK, optionsFor(session.preset));
        throw new UnsavedPointsError(`The last points couldn't be saved. Free up some space on the ${DEVICE}, then finish again.`);
      }
    }
    await stopUpdates();
    if (wasLive) await logQuietly(session.id, 'stop');
    // Paused: the hike ended when the break began. Interrupted: at its last point, not now.
    const end = session.pausedAt ?? (wasLive ? Date.now() : store.get(session.id)?.lastPointAt ?? session.startedAt);
    store.finish(session.id, end);
    store.setPaused(session.id, null);
    endLive();
    notice = null;
  });

/** Stop, and move the unfinished recording to the deleted ones. */
export const discardRecording = () =>
  serial(async () => {
    const store = getStore();
    const session = store.active();
    if (!session) return;
    await stopUpdates();
    flushLive();
    endLive();
    store.finish(session.id, store.get(session.id)?.lastPointAt ?? session.startedAt);
    store.setPaused(session.id, null);
    store.setDeleted(session.id, Date.now());
    notice = null;
  });

/** A note about a recording, given up if storage won't take it. */
function note(sessionId: number, message: string) {
  try {
    getStore().setError(sessionId, message);
  } catch (e) {
    console.error('Could not save the recording:', e);
  }
}

/** "2026-03-05-13-45" */
function fileStamp(t: number) {
  const date = new Date(t);
  const two = (n: number) => String(n).padStart(2, '0');
  return [date.getFullYear(), two(date.getMonth() + 1), two(date.getDate()), two(date.getHours()), two(date.getMinutes())].join('-');
}

/** Zip the track and battery log together and open the share sheet. */
export async function exportRecording(sessionId: number) {
  const store = getStore();
  const session = store.get(sessionId);
  if (!session) throw new Error('This recording no longer exists.');
  const contents = exportFiles(session, store.points(sessionId), store.battery(sessionId));
  const zip = zipSync(Object.fromEntries(Object.entries(contents).map(([name, text]) => [name, strToU8(text)])));

  // In the phone's own time, so the name matches when the hiker set out
  const stamp = fileStamp(session.startedAt);
  const file = new File(Paths.cache, `ometto-${stamp}-${session.preset}-${session.id}.zip`);
  file.create({ overwrite: true });
  file.write(zip);
  try {
    await Sharing.shareAsync(file.uri, { mimeType: 'application/zip', UTI: 'public.zip-archive' });
  } finally {
    file.delete();
  }
}

/**
 * When the app opens: removes recordings deleted long ago, and copies of tracks that
 * picked files, uploads and exports left behind.
 */
export function tidyUp() {
  getStore().removeOldDeleted(Date.now());
  for (const file of new Directory(Paths.cache).list()) {
    if (file instanceof File && /^(ometto|cairn)-.*\.(gpx|zip)$/.test(file.name)) file.delete();
  }
  const picked = new Directory(Paths.cache, 'DocumentPicker');
  if (picked.exists) picked.delete();
}
