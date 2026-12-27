import React from 'react';
import { KeyboardAvoidingView, Modal, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { HEADING_SCALE } from '../constants/Layout';

interface Props {
  visible: boolean;
  title: string;
  onClose: () => void;
  /** Shows a back arrow, for sheets with more than one step. */
  onBack?: () => void;
  children: React.ReactNode;
}

/** A small dialog in the middle of the screen. Scrolls when it's too tall, and stays clear of the keyboard. */
export function Sheet({ visible, title, onClose, onBack, children }: Props) {
  // A SafeAreaView inside a Modal gets no insets, so they are added by hand
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={visible} animationType="fade" transparent onRequestClose={onBack ?? onClose}>
      <KeyboardAvoidingView behavior="padding" style={styles.overlay}>
        <View style={[styles.area, { paddingTop: insets.top + Spacing.gap, paddingBottom: insets.bottom + Spacing.gap }]}>
          <View style={styles.sheet}>
            <View style={styles.titleRow}>
              {onBack && (
                <TouchableOpacity onPress={onBack} style={styles.back} accessibilityRole="button" accessibilityLabel="Back">
                  <Ionicons name="arrow-back" size={24} color={Colors.text} />
                </TouchableOpacity>
              )}
              <Text style={styles.title} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{title}</Text>
              <TouchableOpacity onPress={onClose} style={styles.close} accessibilityRole="button" accessibilityLabel="Close">
                <Ionicons name="close" size={24} color={Colors.text} />
              </TouchableOpacity>
            </View>
            <ScrollView style={styles.body} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">{children}</ScrollView>
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** The full-width button that moves a sheet forward. */
export function SheetButton({ label, onPress, disabled, quiet, isDestructive }: { label: string; onPress: () => void; disabled?: boolean; quiet?: boolean; isDestructive?: boolean }) {
  return (
    <TouchableOpacity
      style={[styles.button, quiet && styles.buttonQuiet, disabled && styles.disabled]}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
    >
      <Text style={[styles.buttonText, quiet && styles.buttonTextQuiet, isDestructive && styles.buttonTextDestructive]}>{label}</Text>
    </TouchableOpacity>
  );
}

export const sheetStyles = StyleSheet.create({
  sub: { fontSize: 14, color: Colors.textSecondary, fontStyle: 'italic', marginBottom: 16 },
  error: { color: Colors.error, fontSize: 14, marginBottom: 16 },
});

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.8)' },
  area: { flex: 1, justifyContent: 'center', alignItems: 'center', paddingHorizontal: Spacing.card },
  sheet: { backgroundColor: Colors.background, width: '100%', maxWidth: 400, flexShrink: 1, padding: Spacing.screen, borderRadius: Radius.sheet, borderWidth: 1, borderColor: Colors.border },
  titleRow: { flexDirection: 'row', alignItems: 'center', marginBottom: 4 },
  title: { flex: 1, fontSize: 28, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  back: { width: 44, height: 44, justifyContent: 'center' },
  close: { width: 44, height: 44, alignItems: 'flex-end', justifyContent: 'center' },
  // Lets the list shrink inside the sheet instead of pushing the sheet off the screen
  body: { flexGrow: 0, flexShrink: 1 },
  button: { backgroundColor: Colors.primary, minHeight: 48, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12, marginBottom: 8, borderRadius: Radius.control },
  buttonQuiet: { backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  buttonText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '600', textAlign: 'center' },
  buttonTextQuiet: { color: Colors.text, fontWeight: '400' },
  buttonTextDestructive: { color: Colors.error },
  disabled: { opacity: 0.5 },
});
