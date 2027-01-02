/** The parts of signing in with Google or Apple that need nothing native, so they can be tested in plain Node. */

export type Provider = 'google' | 'apple';
/** What the server has set up. `apple_native` is Apple's own sheet, in the iOS app. */
export interface Providers {
  google: boolean;
  apple: boolean;
  apple_native: boolean;
}

export const SIGN_IN_FAILED = "That sign-in didn't work. Please try again.";
const EXPIRED = 'This sign-in has expired. Please try again.';

/** Apple's App Store rules want Apple offered wherever Google is, so on iOS Google needs it. */
export function offered(providers: Providers | null, isIos: boolean): Provider[] {
  const hasApple = !!(isIos ? providers?.apple_native : providers?.apple);
  const hasGoogle = !!providers?.google && (hasApple || !isIos);
  return [...(hasApple ? (['apple'] as const) : []), ...(hasGoogle ? (['google'] as const) : [])];
}

/** What the browser came back with: a handoff, or null if the hiker backed out. */
export function readAnswer(params: { handoff?: string | null; social_error?: string | null }): string | null {
  if (params.social_error === 'cancelled') return null;
  if (!params.handoff) throw new Error(SIGN_IN_FAILED);
  return params.handoff;
}

interface Needs {
  storage: { get(key: string): Promise<string | null>; remove(key: string): Promise<void> };
  send: (body: { handoff: string; verifier: string }) => Promise<any>;
}

export const VERIFIER_KEY = 'ometto.socialVerifier';
const taken = new Map<string, Promise<any>>();

/** On signing out, or an old answer arriving again would sign them back in. */
export const forgetHandoffs = () => taken.clear();

/**
 * Trades the handoff for the sign-in, with the secret kept by the device that asked. Android can deliver
 * one answer both to the screen that waits and as a link, so asking again gives the same result.
 */
export function takeHandoff(handoff: string, { storage, send }: Needs): Promise<any> {
  let result = taken.get(handoff);
  if (!result) {
    result = (async () => {
      const verifier = await storage.get(VERIFIER_KEY).catch(() => null);
      if (!verifier) throw new Error(EXPIRED);
      const answer = await send({ handoff, verifier });
      await storage.remove(VERIFIER_KEY).catch(() => {});
      return answer;
    })();
    taken.set(handoff, result);
    // So that it can be tried again, as after a lost connection
    result.catch(() => taken.delete(handoff));
  }
  return result;
}
