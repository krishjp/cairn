import { Platform } from 'react-native';
import { File, Paths } from 'expo-file-system';
import * as Location from 'expo-location';
import * as Sharing from 'expo-sharing';
import { strToU8, zipSync } from 'fflate';
import { exportFiles } from './export';
import { PresetId, taskOptions } from './presets';
import { LOCATION_TASK, adopt, deliveryCount, endLive, flushLive, getStore, goLive, liveSessionId, logBattery } from './task';

/** Longest to wait, when stopping, for fixes the OS side is still holding. */
const DRAIN_MS = 5000;

async function askForLocation() {
  const foreground = await Location.requestForegroundPermissionsAsync();
  if (!foreground.granted) throw new Error('Cairn needs location access to record. You can allow it in the phone settings.');
  if (foreground.android?.accuracy === 'coarse') {
    throw new Error('Cairn only has approximate location. Allow precise location in the phone settings.');
  }
  // On iOS, "Always" lets the system restart the app mid-hike. Recording with the screen locked
  // works without it. Android records through the foreground service and doesn't need it.
  if (Platform.OS !== 'ios') return 'not requested';
  return (await Location.requestBackgroundPermissionsAsync()).status;
}

export async function startRecording(preset: PresetId, startPct: number | null) {
  const backgroundPermission = await askForLocation();
  const options = taskOptions(preset, Platform.OS);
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
    await logBattery(id, 'start');
    await Location.startLocationUpdatesAsync(LOCATION_TASK, options);
  } catch (e) {
    endLive();
    store.remove(id);
    throw e;
  }
}

/** Carry on with a recording that a crash or a restart interrupted. */
export async function resumeRecording() {
  const session = getStore().active();
  if (!session) return;
  if (liveSessionId() !== session.id) await adopt(session);
  await Location.startLocationUpdatesAsync(LOCATION_TASK, taskOptions(session.preset as PresetId, Platform.OS));
}

/** Deferred fixes sit in native memory and are dropped on stop, so ask for them first. */
async function drain(preset: PresetId) {
  const before = deliveryCount();
  await Location.startLocationUpdatesAsync(LOCATION_TASK, {
    ...taskOptions(preset, Platform.OS),
    distanceInterval: 0,
    timeInterval: 1000,
    deferredUpdatesInterval: 0,
  });
  const deadline = Date.now() + DRAIN_MS;
  while (deliveryCount() === before && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

export async function stopRecording() {
  const store = getStore();
  const session = store.active();
  if (!session) return;
  const wasLive = liveSessionId() === session.id;

  if (wasLive) {
    await drain(session.preset as PresetId).catch((e) => store.setError(session.id, `While stopping: ${e.message}`));
  }
  if (await Location.hasStartedLocationUpdatesAsync(LOCATION_TASK).catch(() => false)) {
    await Location.stopLocationUpdatesAsync(LOCATION_TASK);
  }
  if (wasLive) {
    flushLive();
    await logBattery(session.id, 'stop');
    store.finish(session.id, Date.now());
    endLive();
  } else {
    // Interrupted earlier: the hike ended at its last point, not now.
    store.finish(session.id, store.get(session.id)?.lastPointAt ?? session.startedAt);
  }
}

/** Zip the track and battery log together and open the share sheet. */
export async function exportRecording(sessionId: number) {
  const store = getStore();
  const session = store.get(sessionId);
  if (!session) throw new Error('This recording no longer exists.');
  const contents = exportFiles(session, store.points(sessionId), store.battery(sessionId));
  const zip = zipSync(Object.fromEntries(Object.entries(contents).map(([name, text]) => [name, strToU8(text)])));

  const stamp = new Date(session.startedAt).toISOString().slice(0, 16).replace(/[:T]/g, '-');
  const file = new File(Paths.cache, `cairn-${stamp}-${session.preset}-${session.id}.zip`);
  file.create({ overwrite: true });
  file.write(zip);
  await Sharing.shareAsync(file.uri, { mimeType: 'application/zip', UTI: 'public.zip-archive' });
}
