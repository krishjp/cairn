import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';

/** How much room a page leaves under its content, so the buttons never hide the end of it. */
export const ACTIONS_HEIGHT = 68;

/** A trail's actions, floating at the bottom while the page scrolls under them. */
export function TrailActions({ children }: { children: React.ReactNode }) {
  const insets = useSafeAreaInsets();
  return (
    <LinearGradient colors={['transparent', Colors.background]} locations={[0, 0.6]} style={[styles.bar, { paddingBottom: Math.max(insets.bottom - 8, 12) }]} pointerEvents="box-none">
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
  /** Already done, such as a trail that is saved */
  isOn?: boolean;
  /** Takes something away for good */
  isDestructive?: boolean;
  disabled?: boolean;
  children?: React.ReactNode;
}

export function TrailAction({ icon, label, onPress, isMain, isOn, isDestructive, disabled, children }: Props) {
  return (
    <TouchableOpacity style={[styles.button, isMain && styles.main, disabled && { opacity: 0.5 }]} onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label}>
      <Ionicons name={icon} size={isMain ? 20 : 24} color={isMain ? Colors.onPrimary : isDestructive ? Colors.error : isOn ? Colors.primary : Colors.text} />
      {isMain && <Text style={styles.label} numberOfLines={1}>{label}</Text>}
      {children && <View style={styles.under}>{children}</View>}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  bar: { position: 'absolute', left: 0, right: 0, bottom: 0, flexDirection: 'row', gap: 8, paddingTop: 12, paddingHorizontal: Spacing.screen },
  button: { width: 46, height: 46, borderRadius: 23, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  main: { flex: 1, flexDirection: 'row', gap: 8, backgroundColor: Colors.primary, borderColor: Colors.primary },
  label: { color: Colors.onPrimary, fontSize: 15, fontWeight: '700' },
  under: { position: 'absolute', bottom: 5 },
});
