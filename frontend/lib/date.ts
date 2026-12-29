/** Calendar days without a time or time zone, in the format the API uses: "2026-05-01". */

export function toDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function daysAgo(days: number): string {
  const today = new Date();
  return toDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() - days));
}

/** How long ago something was posted, or its date once that is a week or more. */
export function timeAgo(when: string, now = new Date()): string {
  const then = new Date(when);
  const minutes = Math.floor((now.getTime() - then.getTime()) / 60_000);
  const count = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'} ago`;
  // Also when this phone's clock is a little behind the server's
  if (minutes < 1) return 'just now';
  if (minutes < 60) return count(minutes, 'minute');
  if (minutes < 24 * 60) return count(Math.floor(minutes / 60), 'hour');
  const days = Math.floor(minutes / (24 * 60));
  return days < 7 ? count(days, 'day') : then.toLocaleDateString();
}

/** The days of a month in six rows of seven starting on Sunday, with null for the blanks around them. */
export function monthGrid(year: number, month: number): (string | null)[][] {
  const blanks = new Date(year, month, 1).getDay();
  const length = new Date(year, month + 1, 0).getDate();
  const cells: (string | null)[] = [
    ...Array(blanks).fill(null),
    ...Array.from({ length }, (_, i) => toDay(new Date(year, month, i + 1))),
  ];
  // Always six weeks, the most a month touches, so the arrows and what follows stay put
  while (cells.length < 42) cells.push(null);
  return Array.from({ length: cells.length / 7 }, (_, row) => cells.slice(row * 7, row * 7 + 7));
}
