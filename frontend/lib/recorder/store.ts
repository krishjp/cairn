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
  /** Which stretch of the track it belongs to. Left out: the recording's current one. */
  segment?: number;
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
  event: 'start' | 'sample' | 'pause' | 'resume' | 'stop';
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
  /** The latest stretch in which the app was closed, so nothing was recorded. */
  gapFrom: number | null;
  gapTo: number | null;
  /** When the hike was added to an account, whose, and the trail it matched (null: needs sorting). */
  addedAt: number | null;
  addedBy: string | null;
  routeId: number | null;
  /** When the hiker paused; null while not paused. */
  pausedAt: number | null;
  /** The part of the track that counts as the hike. Points outside it are kept, not used. */
  trimFrom: number | null;
  trimTo: number | null;
  /** 1 once the hiker has answered the question about driving. */
  driveAnswered: number | null;
  /** Who asked for it to be added, while it is waiting for a connection. */
  queuedBy: string | null;
  /** When the hiker deleted it. It can be brought back until it is removed for good. */
  deletedAt: number | null;
  /** Random, and sent with the hike so that the server knows this recording if it arrives again. */
  recordingId: string;
};

export type SessionSummary = Session & { points: number; lastPointAt: number | null };

/** Columns added since the first release, in order. */
const ADDED_COLUMNS = ['gapFrom INTEGER', 'gapTo INTEGER', 'addedAt INTEGER', 'addedBy TEXT', 'routeId INTEGER',
  'pausedAt INTEGER', 'trimFrom INTEGER', 'trimTo INTEGER', 'driveAnswered INTEGER', 'deletedAt INTEGER', 'recordingId TEXT', 'queuedBy TEXT'];
export const DB_VERSION = 6;

/** 128 random bits from SQLite, made anew for each row. Says nothing about the phone. */
const NEW_ID = 'lower(hex(randomblob(16)))';

/** How long a deleted recording can be brought back, as in Apple's Photos and Voice Memos. */
export const KEEP_DELETED_DAYS = 30;
const DAY_MS = 24 * 60 * 60 * 1000;

// SCHEMA is the first release's and stays as it was: later columns are added by upgrade().
// synchronous=FULL: with WAL, NORMAL can lose recent commits if the phone dies, which is a likely
// way for a hike to end. Writes are batched, so there are few commits to pay for.
const SCHEMA = `
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA secure_delete = ON;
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

/** Whole days until a deleted recording is removed, at least one. */
export const daysLeft = (deletedAt: number, now: number) =>
  Math.max(1, Math.ceil(KEEP_DELETED_DAYS - (now - deletedAt) / DAY_MS));

/** On-device storage for recordings. Every write is one committed transaction. */
export class Store {
  private db: Db;

  constructor(db: Db) {
    this.db = db;
    db.execSync(SCHEMA);
    this.upgrade();
  }

  /** Bring a database from an earlier release up to date without touching its recordings. */
  private upgrade() {
    const [{ user_version }] = this.db.getAllSync<{ user_version: number }>('PRAGMA user_version', []);
    if (user_version >= DB_VERSION) return;
    this.db.withTransactionSync(() => {
      const existing = this.db.getAllSync<{ name: string }>('PRAGMA table_info(sessions)', []).map((c) => c.name);
      for (const column of ADDED_COLUMNS) {
        if (!existing.includes(column.split(' ')[0])) this.db.execSync(`ALTER TABLE sessions ADD COLUMN ${column}`);
      }
      // The trail being followed, as it was when the hike started, so that it needs no connection
      this.db.execSync('CREATE TABLE IF NOT EXISTS guides (sessionId INTEGER PRIMARY KEY, guide TEXT NOT NULL)');
      this.db.execSync(`UPDATE sessions SET recordingId = ${NEW_ID} WHERE recordingId IS NULL`);
      this.db.execSync(`PRAGMA user_version = ${DB_VERSION}`);
    });
  }

  start(preset: string, setup: object, startPct: number | null, now: number): number {
    if (this.active()) throw new Error('A recording is already in progress.');
    return this.db.runSync(`INSERT INTO sessions (startedAt, preset, setup, startPct, recordingId) VALUES (?, ?, ?, ?, ${NEW_ID})`, [
      now,
      preset,
      JSON.stringify(setup),
      startPct,
    ]).lastInsertRowId;
  }

  setGuide(sessionId: number, guide: string) {
    this.db.runSync('INSERT OR REPLACE INTO guides (sessionId, guide) VALUES (?, ?)', [sessionId, guide]);
  }

  guide(sessionId: number): string | null {
    return this.db.getAllSync<{ guide: string }>('SELECT guide FROM guides WHERE sessionId = ?', [sessionId])[0]?.guide ?? null;
  }

  /** The points saved after a time, to add to what was already read. */
  pointsSince(sessionId: number, t: number): StoredPoint[] {
    return this.db.getAllSync<StoredPoint>(
      'SELECT t, segment, lat, lon, ele, acc FROM points WHERE sessionId = ? AND t > ? ORDER BY t',
      [sessionId, t]
    );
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
           SELECT id, ?, COALESCE(?, segment), ?, ?, ?, ? FROM sessions WHERE id = ?`,
          [p.t, p.segment ?? null, p.lat, p.lon, p.ele, p.acc, sessionId]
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

  /** Saved at once, so a paused hike is still paused after a restart. */
  setPaused(sessionId: number, at: number | null) {
    this.db.runSync('UPDATE sessions SET pausedAt = ? WHERE id = ?', [at, sessionId]);
  }

  /** Keep only this stretch of the track. Two nulls bring back all of it. Nothing is deleted. */
  setTrim(sessionId: number, from: number | null, to: number | null) {
    this.db.runSync('UPDATE sessions SET trimFrom = ?, trimTo = ?, driveAnswered = 1 WHERE id = ?', [from, to, sessionId]);
  }

  answerDrive(sessionId: number) {
    this.db.runSync('UPDATE sessions SET driveAnswered = 1 WHERE id = ?', [sessionId]);
  }

  noteGap(sessionId: number, from: number, to: number) {
    this.db.runSync('UPDATE sessions SET gapFrom = ?, gapTo = ? WHERE id = ?', [from, to, sessionId]);
  }

  markAdded(sessionId: number, userId: string, routeId: number | null, now: number) {
    this.db.runSync('UPDATE sessions SET addedAt = ?, addedBy = ?, routeId = ?, queuedBy = NULL WHERE id = ?', [now, userId, routeId, sessionId]);
  }

  /** Waits to be added to this person's hikes, or no longer does. */
  setQueued(sessionId: number, userId: string | null) {
    this.db.runSync('UPDATE sessions SET queuedBy = ? WHERE id = ? AND endedAt IS NOT NULL', [userId, sessionId]);
  }

  /** The recordings waiting to be added for this person, oldest first. Deleted ones don't go. */
  queued(userId: string): number[] {
    return this.db
      .getAllSync<{ id: number }>('SELECT id FROM sessions WHERE queuedBy = ? AND deletedAt IS NULL ORDER BY id', [userId])
      .map(({ id }) => id);
  }

  finish(sessionId: number, now: number) {
    this.db.runSync('UPDATE sessions SET endedAt = ? WHERE id = ?', [now, sessionId]);
  }

  setEndPct(sessionId: number, endPct: number | null) {
    this.db.runSync('UPDATE sessions SET endPct = ? WHERE id = ?', [endPct, sessionId]);
  }

  /** Null brings it back. */
  setDeleted(sessionId: number, at: number | null) {
    this.db.runSync('UPDATE sessions SET deletedAt = ? WHERE id = ? AND endedAt IS NOT NULL', [at, sessionId]);
  }

  /** Remove what was deleted long enough ago. */
  removeOldDeleted(now: number) {
    const old = this.db.getAllSync<{ id: number }>('SELECT id FROM sessions WHERE deletedAt <= ?', [now - KEEP_DELETED_DAYS * DAY_MS]);
    for (const { id } of old) this.remove(id);
  }

  /** For good. */
  remove(sessionId: number) {
    this.db.withTransactionSync(() => {
      this.db.runSync('DELETE FROM points WHERE sessionId = ?', [sessionId]);
      this.db.runSync('DELETE FROM battery WHERE sessionId = ?', [sessionId]);
      this.db.runSync('DELETE FROM guides WHERE sessionId = ?', [sessionId]);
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
