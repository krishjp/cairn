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
export function dayText(day: string): string {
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

/** A notice as admins see it, with the trail it is on. */
export interface AdminNotice extends TrailNotice {
  trail: { id: number; name: string };
  /** Hikers see it today. */
  is_shown: boolean;
  /** Its last day has passed. */
  is_over: boolean;
  /** Nobody has checked its page for a while. */
  is_due: boolean;
  /** The last day the park's own data had this closure, if it came from there. */
  seen_on: string | null;
}

/** A closure from a park's own data, for an admin to answer. */
export interface ClosureSuggestion extends Pick<TrailNotice, 'kind' | 'text' | 'source_url' | 'start_on' | 'end_on'> {
  id: number;
  version: number;
  source: string;
  /** What the park calls the closed trails, and what it says about them. */
  names: string;
  words: string;
  seen_on: string;
  /** The park no longer lists it. */
  is_gone: boolean;
  trail: { id: number; name: string; length_m: number };
  notice: TrailNotice | null;
  other_notices: TrailNotice[];
}

/** What is typed in the form. Days are empty when a notice has none. */
export interface NoticeDraft {
  kind: TrailNotice['kind'];
  text: string;
  source_url: string;
  start_on: string;
  end_on: string;
}

export const KINDS = (['closure', 'caution', 'permit'] as const).map((kind) => ({ kind, label: LABELS[kind] }));

export function toDraft(notice?: Pick<TrailNotice, 'kind' | 'text' | 'source_url' | 'start_on' | 'end_on'>): NoticeDraft {
  return {
    kind: notice?.kind ?? 'caution',
    text: notice?.text ?? '',
    source_url: notice?.source_url ?? '',
    start_on: notice?.start_on ?? '',
    end_on: notice?.end_on ?? '',
  };
}

function isDay(text: string): boolean {
  const [, year, month, day] = (text.match(/^(\d{4})-(\d{2})-(\d{2})$/) ?? []).map(Number);
  // The last day of a month is day 0 of the next
  return year > 0 && month >= 1 && month <= 12 && day >= 1 && day <= new Date(year, month, 0).getDate();
}

/** What keeps a draft from being saved, or null. */
export function draftProblem(draft: NoticeDraft): string | null {
  const { text, source_url, start_on, end_on } = trimmed(draft);
  if (!text) return 'Write what hikers should know.';
  if (!/^https?:\/\/[^\s/]+\.\S+$/i.test(source_url)) return 'Add the link to the official page, starting with https://';
  if ([start_on, end_on].some((day) => day && !isDay(day))) return 'Write days like 2027-05-28.';
  if (start_on && end_on && end_on < start_on) return 'The last day is before the first day.';
  return null;
}

function trimmed(draft: NoticeDraft): NoticeDraft {
  const { text, source_url, start_on, end_on } = draft;
  return { kind: draft.kind, text: text.trim(), source_url: source_url.trim(), start_on: start_on.trim(), end_on: end_on.trim() };
}

/** A draft as the API takes it. */
export function toFields(draft: NoticeDraft) {
  const { start_on, end_on, ...rest } = trimmed(draft);
  return { ...rest, start_on: start_on || null, end_on: end_on || null };
}

/** The admin's list, with what needs something first. Groups without notices are left out. */
export function groupNotices(notices: AdminNotice[]): { title: string; notices: AdminNotice[] }[] {
  const groups = [
    { title: 'Not checked for a while', notices: notices.filter((n) => n.is_due) },
    { title: 'Past their last day', notices: notices.filter((n) => n.is_over) },
    { title: 'Showing now', notices: notices.filter((n) => n.is_shown && !n.is_due) },
    { title: 'Not started yet', notices: notices.filter((n) => !n.is_shown && !n.is_due && !n.is_over) },
  ];
  return groups.filter((group) => group.notices.length > 0);
}
