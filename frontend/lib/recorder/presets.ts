import type { LocationTaskOptions } from 'expo-location';

// Numeric values of expo-location's Accuracy and ActivityType enums. Written out so this file has
// no native import and can be tested in plain Node.
const ACCURACY_10M = 4; // High: iOS ~10 m, Android high accuracy
const ACCURACY_BEST = 5; // Highest: iOS best, Android high accuracy
const ACTIVITY_FITNESS = 3;

export type PresetId = 'detailed' | 'balanced' | 'saver';

export type Preset = {
  id: PresetId;
  name: string;
  summary: string;
  options: () => LocationTaskOptions;
};

/**
 * What each option does in expo-location 19 (read from its native source):
 * - timeInterval: Android only. The one setting here that lets the GPS rest between fixes.
 * - distanceInterval: drops fixes that are too close together. Apple says larger values let iOS power
 *   down hardware more often, with no figures; at best accuracy don't count on it.
 * - deferredUpdates*: holds fixes in memory and hands them to JS in groups. Saves JS wakeups, not
 *   GPS time, and whatever is being held is lost if the app is killed.
 * - pausesUpdatesAutomatically: iOS only. Does not resume by itself; see task.ts.
 */
export const PRESETS: Record<PresetId, Preset> = {
  detailed: {
    id: 'detailed',
    name: 'Detailed',
    summary: 'Follows every step, with a point every 1 m. Uses the most battery.',
    options: () => ({
      accuracy: ACCURACY_BEST,
      timeInterval: 1000,
      distanceInterval: 1,
      pausesUpdatesAutomatically: false,
    }),
  },
  balanced: {
    id: 'balanced',
    name: 'Balanced',
    summary: 'For most hikes. A point every 3 m.',
    options: () => ({
      accuracy: ACCURACY_10M,
      timeInterval: 3000,
      distanceInterval: 3,
      deferredUpdatesInterval: 60_000,
      pausesUpdatesAutomatically: false,
    }),
  },
  // The level that did well on a real hike
  saver: {
    id: 'saver',
    name: 'Saver',
    summary: 'For long days. A point every 5 m.',
    options: () => ({
      accuracy: ACCURACY_10M,
      timeInterval: 5000,
      distanceInterval: 5,
      deferredUpdatesInterval: 60_000,
      pausesUpdatesAutomatically: false,
    }),
  },
};

export const PRESET_IDS = Object.keys(PRESETS) as PresetId[];

/** The full options handed to startLocationUpdatesAsync. */
export function taskOptions(id: PresetId, os: string): LocationTaskOptions {
  return {
    ...PRESETS[id].options(),
    activityType: ACTIVITY_FITNESS,
    showsBackgroundLocationIndicator: true,
    // In every preset: without it Android limits a backgrounded app to a few fixes an hour.
    foregroundService: {
      notificationTitle: 'Recording your hike',
      notificationBody: 'Ometto is saving your track on this phone.',
      killServiceOnDestroy: false,
    },
  };
}
