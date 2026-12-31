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

/** A trail's actions, floating at the bottom while the page scrolls under them. */
export function TrailActions({ children }: { children: React.ReactNode }) {
  const insets = useSafeAreaInsets();
  // Only while its page is the one on screen: others stay mounted beneath it
  useFocusEffect(useCallback(() => showBottomBar(), []));
  return (
    <LinearGradient colors={['transparent', Colors.background]} locations={[0, 0.16]} style={[styles.bar, { paddingBottom: Math.max(insets.bottom - 8, 12) }]} pointerEvents="box-none">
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
  /** Leads to another page: as wide as the main one, with its name on it, and `isOn` for the page shown */
  isTab?: boolean;
  /** Already done, such as a trail that is saved */
  isOn?: boolean;
  /** Takes something away for good */
  isDestructive?: boolean;
  disabled?: boolean;
  children?: React.ReactNode;
  /** A word under the icon, as its shape alone may not say what it does */
  caption?: string;
}

export function TrailAction({ icon, label, onPress, isMain, isTab, isOn, isDestructive, disabled, children, caption }: Props) {
  return (
    <TouchableOpacity style={[styles.button, (isMain || isTab) && styles.wide, isMain && styles.main, disabled && { opacity: 0.5 }]} onPress={onPress} disabled={disabled} accessibilityRole={isTab ? 'tab' : 'button'} accessibilityLabel={label} aria-selected={isTab ? !!isOn : undefined}>
      <Ionicons name={icon} size={isMain || isTab ? 20 : 24} color={isMain ? Colors.onPrimary : isDestructive ? Colors.error : isOn ? Colors.primary : Colors.text} />
      {(isMain || isTab) && <Text style={[styles.label, isTab && { color: isOn ? Colors.primary : Colors.text }]} numberOfLines={1} maxFontSizeMultiplier={isTab ? 1.2 : undefined}>{label}</Text>}
      {!isMain && caption && <Text style={[styles.caption, isOn && { color: Colors.primary }]} numberOfLines={1} maxFontSizeMultiplier={1.2}>{caption}</Text>}
      {children && <View style={styles.under}>{children}</View>}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  bar: { position: 'absolute', left: 0, right: 0, bottom: 0, flexDirection: 'row', gap: 6, paddingTop: 12, paddingHorizontal: Spacing.screen },
  button: { width: 50, height: 52, borderRadius: Radius.card, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  wide: { flex: 1, flexDirection: 'row', gap: 8 },
  main: { backgroundColor: Colors.primary, borderColor: Colors.primary },
  label: { color: Colors.onPrimary, fontSize: 15, fontWeight: '700' },
  caption: { color: Colors.textSecondary, fontSize: 10, fontWeight: '600', marginTop: 2 },
  under: { position: 'absolute', bottom: 2 },
});
