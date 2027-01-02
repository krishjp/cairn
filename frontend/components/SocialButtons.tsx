import React from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import Svg, { Path, SvgXml } from 'react-native-svg';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useSignInSize } from '../hooks/useSignInSize';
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
  const { scale, height, fontSize } = useSignInSize();
  if (!providers.length) return null;
  return (
    <View style={styles.all}>
      <View style={styles.or}>
        <View style={styles.line} />
        <Text style={styles.orText}>or</Text>
        <View style={styles.line} />
      </View>
      {providers.map((provider) => {
        const isApple = provider === 'apple';
        const label = `Continue with ${isApple ? 'Apple' : 'Google'}`;
        return (
          <TouchableOpacity
            key={provider}
            style={[styles.button, { height, gap: (isApple ? APPLE.gap : GOOGLE.gap) * scale }, isApple && styles.apple, disabled && styles.disabled]}
            onPress={() => onPress(provider)}
            disabled={disabled}
            accessibilityRole="button"
            accessibilityLabel={label}
          >
            <View style={{ width: (isApple ? APPLE.logo : GOOGLE.logo) * scale, height, alignItems: 'center', justifyContent: 'center' }}>
              {provider === busy ? <ActivityIndicator size="small" color="#FFFFFF" /> : isApple ? <AppleLogo scale={scale} height={height} /> : <GoogleLogo size={GOOGLE.logo * scale} />}
            </View>
            <Text style={[styles.label, !isApple && styles.googleLabel, { fontSize }]} allowFontScaling={false} numberOfLines={1} adjustsFontSizeToFit>{label}</Text>
            <View style={styles.border} />
          </TouchableOpacity>
        );
      })}
    </View>
  );
}

function AppleLogo({ scale, height }: { scale: number; height: number }) {
  if (!APPLE_LOGO_SVG) return <Ionicons name="logo-apple" size={23 * scale} color="#FFFFFF" style={styles.appleLogo} aria-hidden />;
  // Its background is as tall as the button, and would show at the edges
  return (
    <View style={styles.appleFile}>
      <SvgXml xml={APPLE_LOGO_SVG} width={APPLE.logo * scale} height={height} style={styles.wholeLogo} aria-hidden />
    </View>
  );
}

function GoogleLogo({ size }: { size: number }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 48 48" aria-hidden>
      <Path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <Path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <Path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <Path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </Svg>
  );
}

// The width of Apple's medium logo, with the space it comes with
const APPLE = { logo: 31, gap: 4 };
// Google's own button has a logo of 20 and a gap of 10 by words of 14. These are the same by words of 19
// https://developers.google.com/identity/branding-guidelines
const GOOGLE = { logo: 27, gap: 14 };

const styles = StyleSheet.create({
  all: { gap: 12, marginTop: 20 },
  or: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 8 },
  line: { flex: 1, height: 1, backgroundColor: Colors.border },
  orText: { color: Colors.textSecondary, fontSize: 14 },
  button: { borderRadius: Radius.control, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12, backgroundColor: '#131314', overflow: 'hidden' },
  // Apple allows only black or white
  apple: { backgroundColor: '#000000' },
  // Google's dark theme, whose outline is on both, so that they match
  border: { ...StyleSheet.absoluteFillObject, borderRadius: Radius.control, borderWidth: 1, borderColor: '#8E918F', pointerEvents: 'none' },
  googleLabel: { color: '#E3E3E3', fontWeight: '500' },
  appleFile: { height: '80%', justifyContent: 'center', overflow: 'hidden' },
  // A browser would shrink it to fit
  wholeLogo: { flexShrink: 0 },
  // The leaf makes it look lower than it is
  appleLogo: { marginTop: -3 },
  label: { flexShrink: 1, color: '#FFFFFF', fontWeight: '600' },
  disabled: { opacity: 0.5 },
});
