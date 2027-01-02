import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Keyboard, Platform, StyleProp, StyleSheet, Text, TextInput, TextInputProps, TouchableOpacity, View, ViewStyle } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { Ionicons } from '@expo/vector-icons';
import * as Linking from 'expo-linking';
import { router, useLocalSearchParams, useNavigationContainerRef } from 'expo-router';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { SocialButtons } from '../../components/SocialButtons';
import { Colors } from '../../constants/Colors';
import { toSessionUser, useAuth } from '../../context/AuthContext';
import { apiRequest } from '../../lib/api';
import { offered, type Provider, type Providers, readAnswer } from '../../lib/handoff';
import { signUp } from '../../lib/signUp';
import { continueWith, finishHandoff } from '../../lib/socialLogin';
import { storage } from '../../lib/storage';
import { STRAVA_ENABLED } from '../../lib/strava';
import { HEADING_SCALE, Radius, Spacing } from '../../constants/Layout';
import { useFocusBorder } from '../../hooks/useFocusBorder';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useSignInSize } from '../../hooks/useSignInSize';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

type Step = 'email' | 'code' | 'link' | 'name';

// Proves that this device asked for the email. The code works only with it, and a link opened without it
// asks first, so nobody can be signed in to someone else's account by a link they were sent.
const REQUEST_KEY = 'cairn.emailRequest';
// For when the link in that email is opened instead, maybe on a new page
const CONNECT_KEY = 'ometto.emailConnect';
const CODE_LENGTH = 6;
/** The server waits this long between emails to an address. */
const RESEND_SECONDS = 15;

const INTRO: Record<Step, { word: string; part: string; definition: string }> = {
  email: { word: 'sign in', part: 'verb', definition: "Enter your email and we'll send you a link and a code. No password needed." },
  code: { word: 'check your email', part: 'verb', definition: '' },
  link: { word: 'sign in', part: 'verb', definition: 'Signing you in.' },
  name: { word: 'welcome', part: 'noun', definition: 'Your email is verified. What should other hikers call you?' },
};
const PRIVACY = [
  { isPrivate: false, title: 'Public', detail: 'Anyone can follow you. New rankings are for everyone by default.' },
  { isPrivate: true, title: 'Private', detail: 'You approve who follows you. New rankings are for friends only by default.' },
];
const SOCIAL_INTRO = { word: 'welcome', part: 'noun', definition: 'One last step. What should other hikers call you?' };
// The same steps either way: the address is checked before there is any account
const CREATE_INTRO = { word: 'create account', part: 'verb', definition: "Enter your email. We'll send a link and a code to check it's yours before the account is made." };

export default function EmailAuth() {
  const { signIn } = useAuth();
  usePageTitle('Sign in');
  const insets = useSafeAreaInsets();
  const { token: linkToken, handoff, social_error: socialError } = useLocalSearchParams<{ token?: string; handoff?: string; social_error?: string }>();
  const [step, setStep] = useState<Step>(linkToken || handoff ? 'link' : 'email');
  const [providers, setProviders] = useState<Providers | null>(null);
  // Signing up with Google or Apple rather than an emailed link or code
  const [isSocial, setIsSocial] = useState(false);
  // Google can't say that this address is still theirs, so a code has to
  const [connect, setConnect] = useState<{ email: string; token: string } | null>(null);
  const [busyProvider, setBusyProvider] = useState<Provider | null>(null);
  useEffect(() => {
    // Without an answer there is still email
    apiRequest<Providers>('/auth/providers').then(setProviders, () => {});
  }, []);
  const [isCreating, setIsCreating] = useState(false);
  // Until another email can be asked for
  const [wait, setWait] = useState(0);
  useEffect(() => {
    if (wait <= 0) return;
    const tick = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(tick);
  }, [wait]);
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  // Nothing is picked for them
  const [isPrivate, setIsPrivate] = useState<boolean | null>(null);
  const [signupToken, setSignupToken] = useState('');
  const [linkEmail, setLinkEmail] = useState<string | null>(null);
  const request = useRef<string | null>(null);
  // Kept for when the link has to be confirmed first
  const linkConnect = useRef<string | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const busy = useRef(false);

  useEffect(() => {
    if (!linkToken) return;
    setStep('link');
    Promise.all([REQUEST_KEY, CONNECT_KEY].map((key) => storage.get(key).catch(() => null))).then(([saved, connecting]) => {
      linkConnect.current = connecting ?? undefined;
      verify({ token: linkToken, request: saved, connect: linkConnect.current });
    });
  }, [linkToken]);

  // Back from Google or Apple in a browser
  const navigation = useNavigationContainerRef();
  useEffect(() => {
    if (!handoff && !socialError) return;
    run(async () => {
      // The page was just loaded, and nothing can navigate before all of it is there
      while (!navigation.isReady()) await new Promise((done) => setTimeout(done, 20));
      // First, so that it isn't left in the address, or put on the page that comes next
      router.setParams({ handoff: undefined, social_error: undefined });
      try {
        const answer = readAnswer({ handoff, social_error: socialError });
        if (answer) await comeIn(await finishHandoff(answer));
        else setStep('email');
      } catch (e) {
        setStep('email');
        throw e;
      }
    });
  }, [handoff, socialError]);

  /** Runs one request at a time and shows its error. */
  const run = async (action: () => Promise<void>) => {
    if (busy.current) return;
    busy.current = true;
    setIsBusy(true);
    setError(null);
    try {
      await action();
    } catch (e: any) {
      setError(e.message);
    } finally {
      busy.current = false;
      setIsBusy(false);
    }
  };

  const finish = async (result: any, isNew = false) => {
    await storage.remove(REQUEST_KEY).catch(() => {});
    await storage.remove(CONNECT_KEY).catch(() => {});
    signIn(toSessionUser(result.user, result.token));
    // A new account is shown around first. Its email is verified by now
    router.replace(isNew ? '/intro?isNew=1' : '/dashboard');
  };

  const emailCode = async (address: string, connecting?: string) => {
    const sent = await apiRequest('/auth/email/start', {
      method: 'POST',
      body: { email: address, redirect_uri: Linking.createURL('/auth/email') },
    });
    request.current = sent.request;
    await storage.set(REQUEST_KEY, sent.request).catch(() => {});
    await (connecting ? storage.set(CONNECT_KEY, connecting) : storage.remove(CONNECT_KEY)).catch(() => {});
    setCode('');
    setWait(RESEND_SECONDS);
    setStep('code');
  };
  const isConnecting = connect?.email === email.trim();
  const connectToken = isConnecting ? connect?.token : undefined;
  const sendEmail = () => run(() => emailCode(email.trim(), connectToken));

  const verify = (body: ({ token: string; request?: string | null; confirmed?: boolean } | { request: string | null; code: string }) & { connect?: string }) =>
    run(async () => {
      const result = await apiRequest('/auth/email/verify', { method: 'POST', body });
      if (result.status === 'confirm') setLinkEmail(result.email);
      else await comeIn(result);
    });

  /** Signed in, or someone new, who still has to choose a name. */
  const comeIn = async (result: any) => {
    if (result.status === 'signed_in') return finish(result);
    if (result.status === 'check_email') {
      setEmail(result.email);
      setConnect({ email: result.email, token: result.connect });
      return emailCode(result.email, result.connect);
    }
    setSignupToken(result.signup_token);
    setIsSocial('name' in result); // Only Google or Apple suggest one
    setName(result.name ?? '');
    setIsPrivate(null); // A choice made for another email isn't carried over
    setStep('name');
  };

  const useProvider = (provider: Provider) =>
    run(async () => {
      setBusyProvider(provider);
      try {
        const result = await continueWith(provider);
        if (result) await comeIn(result);
      } finally {
        setBusyProvider(null);
      }
    });

  const enterCode = (digits: string) =>
    verify({ request: request.current, code: digits, connect: connectToken });
  const changeCode = (text: string) => {
    const digits = text.replace(/\D/g, '').slice(0, CODE_LENGTH);
    setCode(digits);
    if (digits.length === CODE_LENGTH && digits !== code) enterCode(digits);
  };

  const createAccount = () =>
    run(async () => {
      if (isPrivate === null) return;
      await finish(await signUp(signupToken, name, isPrivate), true);
    });

  const startOver = () => {
    setError(null);
    setLinkEmail(null);
    setConnect(null);
    linkConnect.current = undefined;
    storage.remove(CONNECT_KEY).catch(() => {});
    setStep('email');
    router.setParams({ token: undefined });
  };

  const switchTo = (creating: boolean) => {
    setError(null);
    setIsCreating(creating);
  };

  const goBack = () => {
    if (step !== 'email') startOver();
    else if (isCreating) switchTo(false);
    else if (router.canGoBack()) router.back();
    else router.replace('/');
  };

  const intro = step === 'email' && isCreating ? CREATE_INTRO : step === 'name' && isSocial ? SOCIAL_INTRO : INTRO[step];
  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 40 }]} keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets>
        <TouchableOpacity onPress={goBack} style={styles.back} accessibilityRole="button" accessibilityLabel="Go back">
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        <Text style={styles.word} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{intro.word}</Text>
        <Text style={styles.part}>{intro.part} • <Text style={styles.sub}>ometto</Text></Text>
        <Text style={styles.definition}>
          {step === 'code' && isConnecting ? (
            <>To check that it's yours, we sent a code to <Text style={styles.strong}>{email.trim()}</Text>. Enter it within 5 minutes. You only need to do this once.</>
          ) : step === 'code' ? (
            <>We sent a link and a code to <Text style={styles.strong}>{email.trim()}</Text>. Open the link on this device, or enter the code within 5 minutes.</>
          ) : step === 'link' && linkEmail ? (
            <>This link signs you in as <Text style={styles.strong}>{linkEmail}</Text>. Continue only if that's you.</>
          ) : (
            intro.definition
          )}
        </Text>

        {step === 'email' && (
          <>
            <Field
              key="email"
              accessibilityLabel="Email"
              placeholder="you@example.com"
              value={email}
              onChangeText={setEmail}
              onSubmitEditing={sendEmail}
              keyboardType="email-address"
              autoComplete="email"
              textContentType="emailAddress"
              autoCapitalize="none"
              autoCorrect={false}
              // On a phone the keyboard would cover the other ways to sign in
              autoFocus={Platform.OS === 'web'}
            />
            <PrimaryButton label={isCreating ? 'Verify email' : 'Email me a link'} onPress={sendEmail} isBusy={isBusy && !busyProvider} disabled={isBusy || !email.trim()} isSignIn />
            <SocialButtons providers={offered(providers, Platform.OS === 'ios')} onPress={useProvider} disabled={isBusy} busy={busyProvider} />
          </>
        )}
        {step === 'code' && (
          <>
            <Field
              key="code"
              accessibilityLabel="Six-digit code"
              placeholder="000000"
              value={code}
              onChangeText={changeCode}
              keyboardType="number-pad"
              autoComplete="one-time-code"
              textContentType="oneTimeCode"
              style={styles.code}
            />
            <PrimaryButton
              label={isCreating ? 'Verify email' : 'Sign in'}
              onPress={() => enterCode(code)}
              isBusy={isBusy}
              disabled={code.length < CODE_LENGTH}
            />
          </>
        )}
        {step === 'link' && linkToken && linkEmail && !error && (
          <PrimaryButton label="Sign in" onPress={() => verify({ token: linkToken, confirmed: true, connect: linkConnect.current })} isBusy={isBusy} />
        )}
        {step === 'name' && (
          <>
            <Field
              key="name"
              accessibilityLabel="Your name"
              placeholder="Your name"
              value={name}
              onChangeText={setName}
              autoComplete="name"
              textContentType="name"
              autoCapitalize="words"
              maxLength={50}
            />
            <Text style={styles.question}>Should your account be public or private?</Text>
            <View accessibilityRole="radiogroup" accessibilityLabel="Should your account be public or private?" style={styles.options}>
              {PRIVACY.map((option) => {
                const isChosen = option.isPrivate === isPrivate;
                return (
                  <TouchableOpacity
                    key={option.title}
                    style={[styles.option, isChosen && styles.optionChosen]}
                    onPress={() => {
                      Keyboard.dismiss();
                      setIsPrivate(option.isPrivate);
                    }}
                    disabled={isBusy}
                    accessibilityRole="radio"
                    accessibilityLabel={`${option.title}. ${option.detail}`}
                    accessibilityState={{ checked: isChosen }}
                    aria-checked={isChosen}
                  >
                    <Ionicons name={isChosen ? 'radio-button-on' : 'radio-button-off'} size={22} color={isChosen ? Colors.primary : Colors.textSecondary} aria-hidden />
                    <View style={styles.optionText}>
                      <Text style={styles.optionTitle}>{option.title}</Text>
                      <Text style={styles.optionDetail}>{option.detail}</Text>
                    </View>
                  </TouchableOpacity>
                );
              })}
            </View>
            <Text style={styles.hint}>You can change this in settings, and choose who sees each ranking.</Text>
            <PrimaryButton label="Create account" onPress={createAccount} isBusy={isBusy} disabled={!name.trim() || isPrivate === null} />
          </>
        )}

        {error && <Text style={styles.error} accessibilityRole="alert">{error}</Text>}

        {step === 'code' && (
          <QuietButton label={wait > 0 ? `Send a new code in ${wait}s` : 'Send a new code'} onPress={sendEmail} disabled={wait > 0} />
        )}
        {(step === 'code' || linkEmail || error) && step !== 'email' && !(step === 'name' && isSocial) && <QuietButton label="Use a different email" onPress={startOver} />}
        {step === 'name' && isSocial && <QuietButton label="Already have an account? Sign in another way" onPress={startOver} disabled={isBusy} />}
        {step === 'email' && !isCreating && <QuietButton label="New to Ometto? Create account" onPress={() => switchTo(true)} />}
        {step === 'email' && isCreating && <QuietButton label="Already have an account? Sign in" onPress={() => switchTo(false)} />}
        {STRAVA_ENABLED && step === 'email' && !isCreating && (
          <QuietButton label="Joined with Strava? Sign in with Strava" onPress={() => router.push('/auth/strava')} />
        )}
        {step === 'name' && (
          <View style={styles.policies}>
            <Text style={styles.agreement}>By creating an account you agree to the Terms of Use and Privacy Policy.</Text>
            <View style={styles.policyLinks}>
              <QuietButton label="Terms of Use" onPress={() => router.push('/terms')} style={styles.policyLink} />
              <QuietButton label="Privacy Policy" onPress={() => router.push('/privacy')} style={styles.policyLink} />
            </View>
          </View>
        )}
      </PageScroll>
    </Screen>
  );
}

function Field({ style, ...props }: TextInputProps) {
  // Fields here take the focus as they appear
  const { focusStyle, focusProps } = useFocusBorder(props.autoFocus ?? true);
  return (
    <TextInput
      style={[styles.input, { outlineStyle: 'none' } as any, style, focusStyle]}
      {...focusProps}
      placeholderTextColor={Colors.textSecondary}
      selectionColor={Colors.primary}
      autoFocus
      {...props}
    />
  );
}

/** `isSignIn` is for the one above Apple's and Google's, to be their size. */
function PrimaryButton({ label, onPress, isBusy, disabled, isSignIn }: { label: string; onPress: () => void; isBusy: boolean; disabled?: boolean; isSignIn?: boolean }) {
  const { height, fontSize } = useSignInSize();
  return (
    <TouchableOpacity
      style={[styles.button, isSignIn && { height }, (disabled || isBusy) && { opacity: 0.5 }]}
      onPress={onPress}
      disabled={disabled || isBusy}
      accessibilityRole="button"
      accessibilityLabel={label}
    >
      {isBusy ? <ActivityIndicator color={Colors.onPrimary} /> : <Text style={[styles.buttonText, isSignIn && { fontSize }]} allowFontScaling={!isSignIn}>{label}</Text>}
    </TouchableOpacity>
  );
}

function QuietButton({ label, onPress, disabled, style }: { label: string; onPress: () => void; disabled?: boolean; style?: StyleProp<ViewStyle> }) {
  return (
    <TouchableOpacity style={[styles.quiet, style, disabled && { opacity: 0.5 }]} onPress={onPress} disabled={disabled} accessibilityRole="button">
      <Text style={styles.quietText}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  content: { paddingHorizontal: Spacing.screen, paddingTop: 12, paddingBottom: 40 },
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  word: { fontSize: 48, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  part: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  sub: { color: Colors.textSecondary, fontStyle: 'normal', fontWeight: '600' },
  definition: { fontSize: 16, color: Colors.textSecondary, marginTop: 12, marginBottom: 32, lineHeight: 24, fontWeight: '300' },
  strong: { color: Colors.text, fontWeight: '600' },
  input: { height: 56, borderRadius: Radius.control, paddingHorizontal: 16, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, color: Colors.text, fontSize: 18, marginBottom: 12 },
  // No letterSpacing: iOS reuses the field, and the next screen's search kept the spacing
  code: { fontSize: 24 },
  button: { height: 56, borderRadius: Radius.control, backgroundColor: Colors.primary, alignItems: 'center', justifyContent: 'center' },
  buttonText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '600' },
  error: { color: Colors.error, fontSize: 14, marginTop: 16 },
  question: { color: Colors.text, fontSize: 16, fontWeight: '600', marginTop: 12, marginBottom: 12 },
  options: { gap: 8 },
  option: { minHeight: 56, paddingHorizontal: 16, paddingVertical: 12, flexDirection: 'row', alignItems: 'center', gap: 12, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  optionChosen: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  optionText: { flex: 1, minWidth: 0 },
  optionTitle: { fontSize: 16, fontWeight: '600', color: Colors.text },
  optionDetail: { fontSize: 14, lineHeight: 19, color: Colors.textSecondary, marginTop: 2 },
  hint: { color: Colors.textSecondary, fontSize: 13, lineHeight: 18, marginTop: 12, marginBottom: 20 },
  agreement: { color: Colors.textSecondary, fontSize: 13, lineHeight: 18 },
  policies: { marginTop: 16 },
  policyLinks: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 24 },
  policyLink: { marginTop: 0 },
  quiet: { minHeight: 44, justifyContent: 'center', marginTop: 12 },
  quietText: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
});
