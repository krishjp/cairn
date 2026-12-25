/** Permits, closures and cautions on a trail, as shown on its page. */

export interface TrailNotice {
  id: number;
  kind: 'permit' | 'closure' | 'caution';
  text: string;
  source_url: string;
  /** Calendar days, like "2027-12-31" */
  start_on: string | null;
  end_on: string | null;
  checked_on: string;
}

const LABELS = { permit: 'Permit needed', closure: 'Closed', caution: 'Take care' };
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** Written out here, so that phones and browsers show the same text. */
function dayText(day: string): string {
  const [year, month, date] = day.split('-').map(Number);
  return `${MONTHS[month - 1]} ${date}, ${year}`;
}

/** "Closed through December 31, 2027" */
export function noticeTitle({ kind, end_on }: Pick<TrailNotice, 'kind' | 'end_on'>): string {
  return LABELS[kind] + (end_on ? ` through ${dayText(end_on)}` : '');
}

/** "Checked December 25, 2026. See nps.gov for what applies now." */
export function noticeSource({ source_url, checked_on }: Pick<TrailNotice, 'source_url' | 'checked_on'>): string {
  // Not with URL, which phones only have in part
  const site = source_url.replace(/^https?:\/\//i, '').split(/[/?#]/)[0].replace(/^www\./, '');
  return `Checked ${dayText(checked_on)}. See ${site} for what applies now.`;
}
