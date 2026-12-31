import React, { useCallback } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { LinearGradient } from 'expo-linear-gradient';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { showBottomBar } from '../lib/bottomBar';

/** How much room a page leaves under its content, so the buttons never hide the end of it. */
export const ACTIONS_HEIGHT = 76;

/**
 * A page's actions, floating at the bottom while it scrolls under them. `isSmall` is for a page that
 * is mostly for reading: smaller buttons on the right, over a fade that hides less of it.
 */
export function TrailActions({ children, isSmall }: { children: React.ReactNode; isSmall?: boolean }) {
  const insets = useSafeAreaInsets();
  // Only while its page is the one on screen: others stay mounted beneath it
  useFocusEffect(useCallback(() => showBottomBar(), []));
  return (
    <LinearGradient colors={['transparent', Colors.background]} locations={[0, isSmall ? 1 : 0.16]} style={[styles.bar, isSmall && styles.smallBar, { paddingBottom: Math.max(insets.bottom - (isSmall ? 0 : 8), isSmall ? 16 : 12) }]} pointerEvents="box-none">
      {children}
    </LinearGradient>
  );
}

interface Props {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  onPress: () => void;
  /** The thing most people came to do: wide, with its name on it */
  isMain?: boolean;
  /** In a small bar */
  isSmall?: boolean;
  /** Already done, such as a trail that is saved */
  isOn?: boolean;
  /** Takes something away for good */
  isDestructive?: boolean;
  disabled?: boolean;
  children?: React.ReactNode;
  /** A word under the icon, as its shape alone may not say what it does */
  caption?: string;
}

export function TrailAction({ icon, label, onPress, isMain, isSmall, isOn, isDestructive, disabled, children, caption }: Props) {
  return (
    <TouchableOpacity style={[styles.button, isMain && styles.main, isMain && (isSmall ? styles.smallMain : styles.wide), isSmall && styles.small, disabled && { opacity: 0.5 }]} onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label}>
      <Ionicons name={icon} size={isMain || isSmall ? 20 : 24} color={isMain ? Colors.onPrimary : isDestructive ? Colors.error : isOn ? Colors.primary : Colors.text} />
      {isMain && <Text style={styles.label} numberOfLines={1}>{label}</Text>}
      {!isMain && caption && <Text style={[styles.caption, isOn && { color: Colors.primary }]} numberOfLines={1} maxFontSizeMultiplier={1.2}>{caption}</Text>}
      {children && <View style={styles.under}>{children}</View>}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  bar: { position: 'absolute', left: 0, right: 0, bottom: 0, flexDirection: 'row', gap: 6, paddingTop: 12, paddingHorizontal: Spacing.screen },
  button: { width: 50, height: 52, borderRadius: Radius.card, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  wide: { flex: 1 },
  main: { flexDirection: 'row', gap: 8, backgroundColor: Colors.primary, borderColor: Colors.primary },
  smallBar: { justifyContent: 'flex-end' },
  small: { height: 48 },
  smallMain: { width: 'auto', paddingHorizontal: 18 },
  label: { color: Colors.onPrimary, fontSize: 15, fontWeight: '700' },
  caption: { color: Colors.textSecondary, fontSize: 10, fontWeight: '600', marginTop: 2 },
  under: { position: 'absolute', bottom: 2 },
});
