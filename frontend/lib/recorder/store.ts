/** The part of expo-sqlite's sync API used here. Tests pass a node:sqlite adapter instead. */
export type Db = {
  execSync(sql: string): void;
  runSync(sql: string, params: (string | number | null)[]): { lastInsertRowId: number };
  getAllSync<T>(sql: string, params: (string | number | null)[]): T[];
  withTransactionSync(fn: () => void): void;
};

export type Point = {
  t: number;
  lat: number;
  lon: number;
  ele: number | null;
  acc: number | null;
};

export type StoredPoint = Point & { segment: number };

export type BatterySample = {
  t: number;
  /** 0-1, or null where the OS doesn't report it (simulators). iOS 17+ rounds it to about 5%. */
  level: number | null;
  /** expo-battery BatteryState: 0 unknown, 1 unplugged, 2 charging, 3 full, 4 not charging. */
  state: number | null;
  lowPower: boolean | null;
  /** 'active' means the app was on screen. */
  appState: string;
  event: 'start' | 'sample' | 'resume' | 'stop';
};

export type Session = {
  id: number;
  startedAt: number;
  endedAt: number | null;
  preset: string;
  /** JSON: location options, device and build details. */
  setup: string;
  segment: number;
  wakeups: number;
  /** Battery % typed in from the status bar. */
  startPct: number | null;
  endPct: number | null;
  lastError: string | null;
};

export type SessionSummary = Session & { points: number; lastPointAt: number | null };

// synchronous=FULL: with WAL, NORMAL can lose recent commits if the phone dies, which is a likely
// way for a hike to end. Writes are batched, so there are few commits to pay for.
const SCHEMA = `
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  startedAt INTEGER NOT NULL,
  endedAt INTEGER,
  preset TEXT NOT NULL,
  setup TEXT NOT NULL,
  segment INTEGER NOT NULL DEFAULT 0,
  wakeups INTEGER NOT NULL DEFAULT 0,
  startPct REAL,
  endPct REAL,
  lastError TEXT
);
CREATE TABLE IF NOT EXISTS points (
  sessionId INTEGER NOT NULL,
  t INTEGER NOT NULL,
  segment INTEGER NOT NULL,
  lat REAL NOT NULL,
  lon REAL NOT NULL,
  ele REAL,
  acc REAL,
  PRIMARY KEY (sessionId, t)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS battery (
  sessionId INTEGER NOT NULL,
  t INTEGER NOT NULL,
  event TEXT NOT NULL,
  level REAL,
  state INTEGER,
  lowPower INTEGER,
  appState TEXT NOT NULL,
  points INTEGER NOT NULL,
  wakeups INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS battery_session ON battery (sessionId, t);
`;

export type BatteryRow = Omit<BatterySample, 'lowPower'> & {
  lowPower: number | null;
  points: number;
  wakeups: number;
};

const SUMMARY = `SELECT s.*,
  (SELECT COUNT(*) FROM points p WHERE p.sessionId = s.id) AS points,
  (SELECT MAX(t) FROM points p WHERE p.sessionId = s.id) AS lastPointAt
  FROM sessions s`;

/** On-device storage for recordings. Every write is one committed transaction. */
export class Store {
  private db: Db;

  constructor(db: Db) {
    this.db = db;
    db.execSync(SCHEMA);
  }

  start(preset: string, setup: object, startPct: number | null, now: number): number {
    if (this.active()) throw new Error('A recording is already in progress.');
    return this.db.runSync('INSERT INTO sessions (startedAt, preset, setup, startPct) VALUES (?, ?, ?, ?)', [
      now,
      preset,
      JSON.stringify(setup),
      startPct,
    ]).lastInsertRowId;
  }

  /** The recording that hasn't been stopped, including one left behind by a crash. */
  active(): Session | null {
    return this.db.getAllSync<Session>('SELECT * FROM sessions WHERE endedAt IS NULL ORDER BY id DESC LIMIT 1', [])[0] ?? null;
  }

  /** Save a batch of points and how many times JS was woken to collect them. */
  append(sessionId: number, points: Point[], wakeups: number) {
    this.db.withTransactionSync(() => {
      for (const p of points) {
        // Android can deliver the same fix twice, hence OR IGNORE on (sessionId, t).
        this.db.runSync(
          `INSERT OR IGNORE INTO points (sessionId, t, segment, lat, lon, ele, acc)
           SELECT id, ?, segment, ?, ?, ?, ? FROM sessions WHERE id = ?`,
          [p.t, p.lat, p.lon, p.ele, p.acc, sessionId]
        );
      }
      this.db.runSync('UPDATE sessions SET wakeups = wakeups + ? WHERE id = ?', [wakeups, sessionId]);
    });
  }

  logBattery(sessionId: number, s: BatterySample) {
    this.db.runSync(
      `INSERT INTO battery (sessionId, t, event, level, state, lowPower, appState, points, wakeups)
       SELECT id, ?, ?, ?, ?, ?, ?, (SELECT COUNT(*) FROM points WHERE sessionId = sessions.id), wakeups
       FROM sessions WHERE id = ?`,
      [s.t, s.event, s.level, s.state, s.lowPower === null ? null : Number(s.lowPower), s.appState, sessionId]
    );
  }

  /** Start a new track segment, so the export doesn't draw a line across a gap. */
  newSegment(sessionId: number) {
    this.db.runSync('UPDATE sessions SET segment = segment + 1 WHERE id = ?', [sessionId]);
  }

  setError(sessionId: number, message: string) {
    this.db.runSync('UPDATE sessions SET lastError = ? WHERE id = ?', [message, sessionId]);
  }

  finish(sessionId: number, now: number) {
    this.db.runSync('UPDATE sessions SET endedAt = ? WHERE id = ?', [now, sessionId]);
  }

  setEndPct(sessionId: number, endPct: number | null) {
    this.db.runSync('UPDATE sessions SET endPct = ? WHERE id = ?', [endPct, sessionId]);
  }

  remove(sessionId: number) {
    this.db.withTransactionSync(() => {
      this.db.runSync('DELETE FROM points WHERE sessionId = ?', [sessionId]);
      this.db.runSync('DELETE FROM battery WHERE sessionId = ?', [sessionId]);
      this.db.runSync('DELETE FROM sessions WHERE id = ?', [sessionId]);
    });
  }

  list(): SessionSummary[] {
    return this.db.getAllSync<SessionSummary>(`${SUMMARY} ORDER BY s.id DESC`, []);
  }

  get(sessionId: number): SessionSummary | null {
    return this.db.getAllSync<SessionSummary>(`${SUMMARY} WHERE s.id = ?`, [sessionId])[0] ?? null;
  }

  points(sessionId: number): StoredPoint[] {
    return this.db.getAllSync<StoredPoint>(
      'SELECT t, segment, lat, lon, ele, acc FROM points WHERE sessionId = ? ORDER BY t',
      [sessionId]
    );
  }

  battery(sessionId: number): BatteryRow[] {
    return this.db.getAllSync<BatteryRow>(
      `SELECT t, event, level, state, lowPower, appState, points, wakeups
       FROM battery WHERE sessionId = ? ORDER BY t, rowid`,
      [sessionId]
    );
  }
}
