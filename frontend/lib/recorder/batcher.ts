import type { Point } from './store';

export const FLUSH_POINTS = 20;
export const FLUSH_MS = 30_000;

/**
 * Groups points so that storage is written every 20 points or 30 seconds, not on every fix.
 * There is deliberately no timer: it would wake the phone, and only a new fix makes a flush due.
 */
export class Batcher {
  private points: Point[] = [];
  private wakeups = 0;
  private lastFlush: number;
  private write: (points: Point[], wakeups: number) => void;

  constructor(write: (points: Point[], wakeups: number) => void, now: number) {
    this.write = write;
    this.lastFlush = now;
  }

  add(points: Point[], now: number) {
    this.points.push(...points);
    this.wakeups += 1;
    if (this.points.length >= FLUSH_POINTS || now - this.lastFlush >= FLUSH_MS) this.flush(now);
  }

  flush(now: number) {
    this.lastFlush = now;
    if (this.wakeups === 0) return;
    // Cleared only after the write succeeds, so a failed write is retried with the next batch.
    this.write(this.points, this.wakeups);
    this.points = [];
    this.wakeups = 0;
  }
}
