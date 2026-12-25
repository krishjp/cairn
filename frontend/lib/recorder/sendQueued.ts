/** The one outbox of this run of the app. See outbox.ts. */
import { createOutbox } from './outbox';
import { getStore } from './task';
import { type Added, addToHikes } from './upload';

type Api = Parameters<typeof addToHikes>[2];

let api: Api;
let userId = '';

const outbox = createOutbox<Added>({
  waiting: (id) => getStore().queued(id),
  send: (sessionId) => addToHikes(sessionId, userId, api),
  giveUp: (sessionId) => getStore().setQueued(sessionId, null),
});

export const { getState: getSent, subscribe: subscribeSent } = outbox;

export function sendQueued(user: string, request: Api): Promise<void> {
  [userId, api] = [user, request];
  return outbox.flush(user);
}
