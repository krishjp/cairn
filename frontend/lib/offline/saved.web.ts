import type { SavedTrail } from './saved';

export type { SavedTrail };

/** Trails are only saved on phones. */
export const readSaved = (_id: number): SavedTrail | null => null;
export const listSaved = (): SavedTrail[] => [];
export const writeSaved = (_saved: SavedTrail) => {};
