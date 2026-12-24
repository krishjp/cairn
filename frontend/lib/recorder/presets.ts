import type { LocationTaskOptions } from 'expo-location';

// Numeric values of expo-location's Accuracy and ActivityType enums. Written out so this file has
// no native import and can be tested in plain Node.
const ACCURACY_100M = 3; // Balanced: iOS ~100 m, Android "balanced power" (often no GPS at all)
const ACCURACY_10M = 4; // High: iOS ~10 m, Android high accuracy
const ACCURACY_BEST = 5; // Highest: iOS best, Android high accuracy
const ACTIVITY_FITNESS = 3;

export type PresetId = 'detailed' | 'balanced' | 'saver';

export type Preset = {
  id: PresetId;
  name: string;
  summary: string;
  options: (os: string) => LocationTaskOptions;
};

/**
 * What each option does in expo-location 19 (read from its native source):
 * - timeInterval: Android only. The one setting here that lets the GPS rest between fixes.
 * - distanceInterval: drops fixes that are too close together. On iOS the GPS stays on regardless.
 * - deferredUpdates*: holds fixes in memory and hands them to JS in groups. Saves JS wakeups, not
 *   GPS time, and whatever is being held is lost if the app is killed.
 * - pausesUpdatesAutomatically: iOS only. Does not resume by itself; see task.ts.
 */
export const PRESETS: Record<PresetId, Preset> = {
  detailed: {
    id: 'detailed',
    name: 'Detailed',
    summary: 'Best accuracy, a point every 5 m. The reference track.',
    options: () => ({
      accuracy: ACCURACY_BEST,
      timeInterval: 1000,
      distanceInterval: 5,
      pausesUpdatesAutomatically: false,
    }),
  },
  balanced: {
    id: 'balanced',
    name: 'Balanced',
    summary: '10 m accuracy, a point every 10 m, delivered once a minute.',
    options: () => ({
      accuracy: ACCURACY_10M,
      timeInterval: 5000,
      distanceInterval: 10,
      deferredUpdatesInterval: 60_000,
      pausesUpdatesAutomatically: false,
    }),
  },
  saver: {
    id: 'saver',
    name: 'Saver',
    summary: 'Coarser track, delivered every 5 minutes. May miss turns.',
    options: (os) => ({
      // iOS ignores timeInterval, so asking for less accuracy is the only way to ease off the GPS.
      // On Android the same accuracy level can mean no fixes away from Wi-Fi and cell towers, so
      // keep GPS there and space the fixes out instead.
      accuracy: os === 'ios' ? ACCURACY_100M : ACCURACY_10M,
      timeInterval: 30_000,
      distanceInterval: 25,
      deferredUpdatesInterval: 300_000,
      pausesUpdatesAutomatically: true,
    }),
  },
};

export const PRESET_IDS = Object.keys(PRESETS) as PresetId[];

/** The full options handed to startLocationUpdatesAsync. */
export function taskOptions(id: PresetId, os: string): LocationTaskOptions {
  return {
    ...PRESETS[id].options(os),
    activityType: ACTIVITY_FITNESS,
    showsBackgroundLocationIndicator: true,
    // In every preset: without it Android limits a backgrounded app to a few fixes an hour.
    foregroundService: {
      notificationTitle: 'Recording your hike',
      notificationBody: 'Cairn is saving your track on this phone.',
      killServiceOnDestroy: false,
    },
  };
}
