import React, { useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, Text, View, TouchableOpacity } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import * as AuthSession from 'expo-auth-session';
import { router, useLocalSearchParams } from 'expo-router';
import { Colors } from '../../constants/Colors';
import { toSessionUser, useAuth } from '../../context/AuthContext';
import { apiRequest } from '../../lib/api';
import { STRAVA_ENABLED } from '../../lib/strava';
import { goBack } from '../../lib/navigation';
import { Spacing } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { LoadingBar } from '../../components/LoadingBar';

// Browsers often block pop-ups, so on the web the whole page goes to Strava and
// comes back here. The one-time code proves this tab started the login, so a link
// carrying someone else's token is ignored.
const LOGIN_CODE_KEY = 'cairn.strava-login';

function startWebLogin(isLinking: boolean): string {
  const code = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');
  sessionStorage.setItem(LOGIN_CODE_KEY, code);
  return `${window.location.origin}/auth/strava?${isLinking ? 'mode=link&' : ''}login=${code}`;
}

/** The params Strava login came back with, or null if this tab isn't finishing one. */
function takeWebLoginResult(): URLSearchParams | null {
  const params = new URLSearchParams(window.location.search);
  if (!params.has('status')) return null;

  const code = sessionStorage.getItem(LOGIN_CODE_KEY);
  sessionStorage.removeItem(LOGIN_CODE_KEY);
  // Keep the token out of the address bar and history.
  window.history.replaceState(window.history.state, '', window.location.pathname);
  if (!code || params.get('login') !== code) throw new Error('This login link has expired. Please try again.');
  return params;
}

export default function StravaAuth() {
  const { signIn, updateUser, api, token: sessionToken, isLoading } = useAuth();
  // Settings opens this screen with mode=link, to connect Strava to the signed-in account
  const isLinking = useLocalSearchParams<{ mode?: string }>().mode === 'link';
  const [error, setError] = useState<string | null>(null);
  usePageTitle('Connect Strava');

  const started = useRef(false);

  useEffect(() => {
    if (isLoading || started.current) return;
    started.current = true;
    if (!STRAVA_ENABLED || (isLinking && !sessionToken)) router.replace('/');
    else startAuth();
  }, [isLoading]);

  const finishLogin = async (params: URLSearchParams) => {
    const token = params.get('token');
    if (params.get('status') !== 'success' || !token) throw new Error('Authentication failed');

    // Fetch the actual profile securely using the token
    signIn(toSessionUser(await apiRequest('/users/me', { token }), token));
    router.replace('/dashboard');
  };

  const finishLink = async (params: URLSearchParams) => {
    if (params.get('status') !== 'link') throw new Error("Strava didn't confirm the connection");
    const profile = await api('/strava/link/finish', {
      method: 'POST',
      body: { code: params.get('code'), state: params.get('state') },
    });
    updateUser(profile);
    // The trip to Strava reloaded the web app, so there is no Settings screen to go back to
    if (Platform.OS === 'web') router.replace('/settings');
    else goBack();
  };

  const finish = (params: URLSearchParams) => (isLinking ? finishLink(params) : finishLogin(params));

  const getAuthUrl = async (redirectUri: string): Promise<string> => {
    const query = { redirect_uri: redirectUri };
    const { url } = isLinking
      ? await api('/strava/link/start', { method: 'POST', query })
      : await apiRequest('/strava/authorize', { query });
    return url;
  };

  const startAuth = async () => {
    try {
      setError(null);

      if (Platform.OS === 'web') {
        const params = takeWebLoginResult();
        if (params) return await finish(params);

        window.location.replace(await getAuthUrl(startWebLogin(isLinking)));
        return;
      }

      const redirectUri = AuthSession.makeRedirectUri();

      const result = await WebBrowser.openAuthSessionAsync(await getAuthUrl(redirectUri), redirectUri);

      if (result.type === 'success' && result.url) {
        await finish(new URL(result.url).searchParams);
      } else {
        goBack();
      }
    } catch (err: any) {
      console.error(err);
      setError(err.message || 'An error occurred during authentication');
    }
  };

  if (error) {
    return (
      <View style={styles.container}>
        <Text style={styles.errorText}>Oops! {error}</Text>
        <TouchableOpacity onPress={startAuth} style={{ minHeight: 44, justifyContent: 'center', paddingHorizontal: 12 }} accessibilityRole="button">
          <Text style={styles.retryText}>Tap to try again</Text>
        </TouchableOpacity>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <LoadingBar />
      <Text style={styles.text}>Connecting to Strava...</Text>
      <Text style={styles.subtext}>You will be redirected to Strava to authorize Ometto.</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.background,
    justifyContent: 'center',
    alignItems: 'center',
    padding: Spacing.screen,
  },
  text: {
    color: Colors.text,
    marginTop: 20,
    fontSize: 18,
    fontWeight: '600',
  },
  subtext: {
    color: Colors.textSecondary,
    marginTop: 10,
    fontSize: 14,
    textAlign: 'center',
    lineHeight: 20,
  },
  errorText: {
    color: '#FF5252',
    fontSize: 16,
    textAlign: 'center',
    marginBottom: 20,
  },
  retryText: {
    color: Colors.primary,
    fontSize: 16,
    fontWeight: 'bold',
  }
});
