/** A review needs the hike, so saving one for a recording adds it to the hikes. */
import { sendQueued } from './recorder/sendQueued';
import { getStore } from './recorder/task';

export function addRecordingToHikes(sessionId: number, userId: string, api: Parameters<typeof sendQueued>[1]) {
  getStore().setQueued(sessionId, userId);
  sendQueued(userId, api).catch((e) => console.error('Could not send hikes:', e));
}
