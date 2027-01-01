import { Platform } from 'react-native';
import * as AppleAuthentication from 'expo-apple-authentication';
import * as Crypto from 'expo-crypto';
import * as Linking from 'expo-linking';
import * as WebBrowser from 'expo-web-browser';
import { apiRequest } from './api';
import { type Provider, readAnswer, takeHandoff, VERIFIER_KEY } from './handoff';
import { storage } from './storage';

export const finishHandoff = (handoff: string) =>
  takeHandoff(handoff, { storage, send: (body) => apiRequest('/auth/social/finish', { method: 'POST', body }) });

/** Apple's own sheet, which iOS shows over the app. */
async function appleSheet(): Promise<any> {
  const { nonce, request } = await apiRequest('/auth/apple/sheet/start', { method: 'POST' });
  let credential: AppleAuthentication.AppleAuthenticationCredential;
  try {
    credential = await AppleAuthentication.signInAsync({
      requestedScopes: [AppleAuthentication.AppleAuthenticationScope.FULL_NAME, AppleAuthentication.AppleAuthenticationScope.EMAIL],
      nonce,
    });
  } catch (e: any) {
    if (e.code === 'ERR_REQUEST_CANCELED') return null;
    throw new Error("Apple couldn't sign you in. Please try again.");
  }
  const { givenName, familyName } = credential.fullName ?? {};
  return apiRequest('/auth/apple/sheet/finish', {
    method: 'POST',
    body: {
      request,
      identity_token: credential.identityToken,
      authorization_code: credential.authorizationCode,
      name: [givenName, familyName].filter(Boolean).join(' ') || null,
    },
  });
}

/**
 * Signs in with Google or Apple. Gives the server's answer, or null if the hiker backed out. In a browser
 * the whole page leaves, since pop-ups are often blocked, and the sign-in screen takes up the answer.
 */
export async function continueWith(provider: Provider): Promise<any> {
  if (provider === 'apple' && Platform.OS === 'ios') return appleSheet();

  const verifier = Array.from(Crypto.getRandomBytes(32), (b) => b.toString(16).padStart(2, '0')).join('');
  const challenge = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, verifier);
  const redirectUri = Linking.createURL('/auth/email');
  const { url } = await apiRequest(`/auth/${provider}/authorize`, { query: { redirect_uri: redirectUri, challenge } });
  await storage.set(VERIFIER_KEY, verifier);

  if (Platform.OS === 'web') {
    window.location.assign(url);
    return null;
  }
  const result = await WebBrowser.openAuthSessionAsync(url, redirectUri);
  if (result.type !== 'success') return null;
  const { searchParams } = new URL(result.url);
  const handoff = readAnswer({ handoff: searchParams.get('handoff'), social_error: searchParams.get('social_error') });
  return handoff && finishHandoff(handoff);
}
