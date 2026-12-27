/**
 * Photos are uploaded one at a time in the background, so nobody waits on a screen for them.
 * One that can't be sent for now is tried again. One the server refuses says why, and stays
 * until it is removed.
 */

import { useEffect, useSyncExternalStore } from 'react';
import { AppState } from 'react-native';
import { useAuth } from '../context/AuthContext';
import type { ApiOptions } from './api';
import { getIsOffline, subscribe as subscribeConnection } from './connection';
import type { Picked } from './media';
import { dropFile, formFile, keepFile, readQueue, writeQueue } from './photoStore';

export interface Upload {
  id: string;
  userId: string;
  /** The hike whose review it goes on. Without one, it is the profile picture. */
  activityId?: string;
  uri: string;
  /** Longitude and latitude it was taken at. */
  at?: [number, number];
  /** Why the server refused it. */
  error?: string;
}

type Send = (path: string, options: ApiOptions) => Promise<any>;

/** The wait after a failure doubles from this, up to the longest. */
const FIRST_WAIT_MS = 5_000;
const LONGEST_WAIT_MS = 5 * 60_000;

let uploads: Upload[] | null = null;
let sender: { userId: string; send: Send } | null = null;
let isSending = false;
let wait = FIRST_WAIT_MS;
let timer: ReturnType<typeof setTimeout> | undefined;
/** Counts uploads that arrived, for screens to load again. */
let arrived = 0;
const listeners = new Set<() => void>();

const all = () => (uploads ??= readQueue());

function set(next: Upload[]) {
  uploads = next;
  writeQueue(next);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function addUploads(userId: string, photos: Picked[], activityId?: string) {
  const added = photos.map(({ uri, at }) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    return { id, userId, activityId, at, uri: keepFile(uri, id) };
  });
  // Only the latest profile picture is worth sending
  const kept = activityId ? all() : all().filter((each) => each.activityId || each.userId !== userId);
  set([...kept, ...added]);
  sendNext();
}

export function removeUpload(id: string) {
  const gone = all().find((each) => each.id === id);
  if (gone) dropFile(gone.uri);
  set(all().filter((each) => each.id !== id));
}

export function retryUpload(id: string) {
  set(all().map((each) => (each.id === id ? { ...each, error: undefined } : each)));
  sendNext();
}

async function sendNext() {
  if (isSending || !sender) return;
  const { userId, send } = sender;
  const next = all().find((each) => each.userId === userId && !each.error);
  if (!next) return;
  isSending = true;
  clearTimeout(timer);
  try {
    const body = new FormData();
    body.append('file', await formFile(next.uri));
    if (next.at) {
      body.append('lon', String(next.at[0]));
      body.append('lat', String(next.at[1]));
    }
    await send(next.activityId ? `/activities/${next.activityId}/photos` : '/me/avatar', {
      method: next.activityId ? 'POST' : 'PUT',
      body,
    });
    wait = FIRST_WAIT_MS;
    arrived += 1;
    removeUpload(next.id);
  } catch (e: any) {
    const status: number = e?.status ?? 0;
    // Refusals that trying again won't change. A lost connection or a busy server will pass
    if (status >= 400 && status < 500 && ![401, 408, 429].includes(status)) {
      set(all().map((each) => (each.id === next.id ? { ...each, error: e.message } : each)));
    } else {
      timer = setTimeout(sendNext, wait);
      wait = Math.min(wait * 2, LONGEST_WAIT_MS);
      isSending = false;
      return;
    }
  }
  isSending = false;
  sendNext();
}

/** Sends what is waiting while this person is signed in: at once, on coming back and on reconnecting. */
export function usePhotoUploads() {
  const { api, user } = useAuth();
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return;
    sender = { userId, send: api };
    const again = () => {
      wait = FIRST_WAIT_MS;
      sendNext();
    };
    again();
    const offConnection = subscribeConnection(() => !getIsOffline() && again());
    const app = AppState.addEventListener('change', (state) => state === 'active' && again());
    return () => {
      sender = null;
      clearTimeout(timer);
      offConnection();
      app.remove();
    };
  }, [userId, api]);
}

/** What this person still has waiting. */
export function useUploads(userId: string | undefined): Upload[] {
  const list = useSyncExternalStore(subscribe, all, all);
  return list.filter((each) => each.userId === userId);
}

/** Changes each time a photo has arrived. */
export const useArrived = () => useSyncExternalStore(subscribe, () => arrived, () => arrived);
