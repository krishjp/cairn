import React from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import Svg, { Path, SvgXml } from 'react-native-svg';
import { Colors } from '../constants/Colors';
import { HEADING_SCALE, Radius, SIGN_IN_BUTTON } from '../constants/Layout';
import type { Provider } from '../lib/handoff';

// Apple's own file, which its licence keeps out of this public repository. See DEVELOPMENT.md
const APPLE_LOGO = process.env.EXPO_PUBLIC_APPLE_LOGO;
const APPLE_LOGO_SVG = APPLE_LOGO ? atob(APPLE_LOGO) : null;

interface Props {
  providers: Provider[];
  onPress: (provider: Provider) => void;
  disabled: boolean;
  /** The one that was pressed, while it is under way. */
  busy: Provider | null;
}

/** "Continue with Apple" and "Continue with Google", alike and quieter than the button for email. */
export function SocialButtons({ providers, onPress, disabled, busy }: Props) {
  if (!providers.length) return null;
  return (
    <View style={styles.all}>
      <View style={styles.or}>
        <View style={styles.line} />
        <Text style={styles.orText}>or</Text>
        <View style={styles.line} />
      </View>
      {providers.map((provider) => (
        <TouchableOpacity
          key={provider}
          style={[styles.button, provider === 'apple' && styles.apple, disabled && styles.disabled]}
          onPress={() => onPress(provider)}
          disabled={disabled}
          accessibilityRole="button"
          accessibilityLabel={`Continue with ${provider === 'apple' ? 'Apple' : 'Google'}`}
        >
          <View style={styles.logo}>
            {provider === busy ? <ActivityIndicator size="small" color={Colors.text} /> : provider === 'apple' ? <AppleLogo /> : <GoogleLogo />}
          </View>
          <Text style={styles.label} maxFontSizeMultiplier={HEADING_SCALE}>Continue with {provider === 'apple' ? 'Apple' : 'Google'}</Text>
          {/* On top, since Apple's file has a background as tall as the button */}
          <View style={styles.border} />
        </TouchableOpacity>
      ))}
    </View>
  );
}

function AppleLogo() {
  if (!APPLE_LOGO_SVG) return <Ionicons name="logo-apple" size={23} color="#FFFFFF" style={styles.appleLogo} aria-hidden />;
  return <SvgXml xml={APPLE_LOGO_SVG} width={LOGO_WIDTH} height={SIGN_IN_BUTTON.height} aria-hidden />;
}

function GoogleLogo() {
  return (
    <Svg width={20} height={20} viewBox="0 0 48 48" aria-hidden>
      <Path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <Path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <Path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <Path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </Svg>
  );
}

// Of Apple's medium logo, with the space it comes with
const LOGO_WIDTH = 31;

const styles = StyleSheet.create({
  all: { gap: 12, marginTop: 20 },
  or: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 8 },
  line: { flex: 1, height: 1, backgroundColor: Colors.border },
  orText: { color: Colors.textSecondary, fontSize: 14 },
  button: { height: SIGN_IN_BUTTON.height, borderRadius: Radius.control, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: '#131314', overflow: 'hidden' },
  border: { ...StyleSheet.absoluteFillObject, borderRadius: Radius.control, borderWidth: 1, borderColor: Colors.border, pointerEvents: 'none' },
  // Apple allows only black or white
  apple: { backgroundColor: '#000000' },
  logo: { width: LOGO_WIDTH, alignItems: 'center' },
  // The leaf makes it look lower than it is
  appleLogo: { marginTop: -3 },
  label: { color: '#FFFFFF', fontSize: SIGN_IN_BUTTON.fontSize, fontWeight: '600' },
  disabled: { opacity: 0.5 },
});
