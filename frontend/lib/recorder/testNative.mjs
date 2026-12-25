/**
 * Runs the real task.ts and recorder.ts in plain Node: the native modules are swapped for fakes,
 * and `?run=n` on an import gives a fresh copy of them, as after the app has been killed.
 */
import { registerHooks } from 'node:module';
import { openNodeDb } from './testDb.mjs';

export const phone = {
  clock: Date.UTC(2026, 0, 1, 12),
  permission: true,
  /** Whether the OS is sending locations to the task. */
  isUpdating: false,
  starts: 0,
  appState: 'active',
  listeners: [],
  task: null,
  /** Set to make writing points fail, as on a full disk. */
  isFull: false,
  db: null,
  /** Metres north of the trailhead, moved by walk(). */
  at: 0,
};

Date.now = () => phone.clock;
globalThis.__DEV__ = false;
console.error = () => {};

export function newPhone() {
  Object.assign(phone, { clock: Date.UTC(2026, 0, 1, 12), permission: true, isUpdating: false, starts: 0, listeners: [], task: null, isFull: false, at: 0 });
  const db = openNodeDb(':memory:');
  phone.db = {
    ...db,
    runSync(sql, params) {
      if (phone.isFull && sql.includes('INTO points')) throw new Error('database or disk is full');
      return db.runSync(sql, params);
    },
  };
}

const location = () => ({
  timestamp: phone.clock,
  coords: { latitude: 37 + phone.at / 111_195, longitude: -119, altitude: 1200, accuracy: 5 },
});

export const deliver = (locations = [location()]) => phone.task({ data: { locations }, error: null });

/** Walk for this long at this speed, with a fix every ten seconds. */
export async function walk(seconds, mps = 1.2) {
  for (let s = 10; s <= seconds; s += 10) {
    phone.clock += 10_000;
    phone.at += mps * 10;
    if (phone.isUpdating) await deliver();
  }
}

export const fakes = {
  AppState: {
    get currentState() {
      return phone.appState;
    },
    addEventListener: (_, listener) => (phone.listeners.push(listener), { remove() {} }),
  },
  Platform: { OS: 'ios', Version: '26', constants: {} },
  Location: {
    requestForegroundPermissionsAsync: async () => ({ granted: phone.permission }),
    getForegroundPermissionsAsync: async () => ({ granted: phone.permission }),
    requestBackgroundPermissionsAsync: async () => ({ status: 'granted' }),
    hasStartedLocationUpdatesAsync: async () => phone.isUpdating,
    stopLocationUpdatesAsync: async () => void (phone.isUpdating = false),
    async startLocationUpdatesAsync(_, options) {
      phone.isUpdating = true;
      phone.starts += 1;
      // What draining asks for: a fix straight away
      if (options.distanceInterval === 0) await deliver();
    },
  },
  openDatabaseSync: () => phone.db,
};
globalThis.fakes = fakes;
globalThis.phone = phone;

const module = (source) => `data:text/javascript,${encodeURIComponent(source)}`;
const reexport = (object, names) => names.map((n) => `export const ${n} = (...a) => globalThis.fakes.${object}.${n}(...a);`).join('');
const STUBS = {
  'react-native': 'export const AppState = globalThis.fakes.AppState; export const Platform = globalThis.fakes.Platform;',
  'expo-location': reexport('Location', Object.keys(fakes.Location)),
  'expo-sqlite': 'export const openDatabaseSync = () => globalThis.fakes.openDatabaseSync();',
  'expo-task-manager': 'export const defineTask = (_, task) => { globalThis.phone.task = task; };',
  'expo-battery': 'export const getBatteryLevelAsync = async () => 0.8, getBatteryStateAsync = async () => 1, isLowPowerModeEnabledAsync = async () => false;',
  'expo-file-system': 'export class File { constructor(...parts) { this.uri = parts.join("/"); this.name = parts.at(-1); } create() {} write() {} delete() {} } export class Directory { list() { return []; } } export const Paths = {};',
  'expo-sharing': 'export const shareAsync = async () => {};',
};

registerHooks({
  resolve(specifier, context, next) {
    if (specifier in STUBS) return { url: module(STUBS[specifier]), shortCircuit: true };
    if (specifier.startsWith('.') && context.parentURL?.includes('/lib/recorder/')) {
      const [parent, run] = context.parentURL.split('?');
      const url = new URL(/\.[a-z]+$/.test(specifier) ? specifier : `${specifier}.ts`, parent).href;
      return { url: run && url.endsWith('.ts') ? `${url}?${run}` : url, shortCircuit: true };
    }
    return next(specifier, context);
  },
});

let runs = 0;
/** The app as it is after being opened afresh: nothing in memory, the database as it was. */
export async function launch() {
  runs += 1;
  phone.listeners = [];
  const load = (name) => import(new URL(`./${name}.ts?run=${runs}`, import.meta.url).href);
  const [recorder, task, summary, upload] = await Promise.all([load('recorder'), load('task'), load('summary'), load('upload')]);
  return { recorder, task, summary, upload, store: task.getStore() };
}
