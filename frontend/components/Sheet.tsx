import React from 'react';
import { KeyboardAvoidingView, Modal, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';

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
  return (
    <Modal visible={visible} animationType="fade" transparent onRequestClose={onBack ?? onClose}>
      <KeyboardAvoidingView behavior="padding" style={styles.overlay}>
        <SafeAreaView style={styles.area}>
          <View style={styles.sheet}>
            <View style={styles.titleRow}>
              {onBack && (
                <TouchableOpacity onPress={onBack} style={styles.back} accessibilityRole="button" accessibilityLabel="Back">
                  <Ionicons name="arrow-back" size={24} color={Colors.text} />
                </TouchableOpacity>
              )}
              <Text style={styles.title} accessibilityRole="header">{title}</Text>
              <TouchableOpacity onPress={onClose} style={styles.close} accessibilityRole="button" accessibilityLabel="Close">
                <Ionicons name="close" size={24} color={Colors.text} />
              </TouchableOpacity>
            </View>
            <ScrollView style={styles.body} keyboardShouldPersistTaps="handled">{children}</ScrollView>
          </View>
        </SafeAreaView>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** The full-width button that moves a sheet forward. */
export function SheetButton({ label, onPress, disabled, quiet }: { label: string; onPress: () => void; disabled?: boolean; quiet?: boolean }) {
  return (
    <TouchableOpacity
      style={[styles.button, quiet && styles.buttonQuiet, disabled && styles.disabled]}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
    >
      <Text style={[styles.buttonText, quiet && styles.buttonTextQuiet]}>{label}</Text>
    </TouchableOpacity>
  );
}

export const sheetStyles = StyleSheet.create({
  sub: { fontSize: 14, color: Colors.textSecondary, fontStyle: 'italic', marginBottom: 16 },
  error: { color: Colors.error, fontSize: 14, marginBottom: 16 },
});

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.8)' },
  area: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 20 },
  sheet: { backgroundColor: Colors.background, width: '100%', maxWidth: 400, maxHeight: '100%', padding: 24, borderWidth: 1, borderColor: Colors.border },
  titleRow: { flexDirection: 'row', alignItems: 'center', marginBottom: 4 },
  title: { flex: 1, fontSize: 28, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  back: { width: 40, height: 44, justifyContent: 'center' },
  close: { width: 44, height: 44, alignItems: 'flex-end', justifyContent: 'center' },
  // Lets the list shrink inside maxHeight instead of pushing the sheet off the screen
  body: { flexGrow: 0, flexShrink: 1 },
  button: { backgroundColor: Colors.primary, minHeight: 48, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12, marginBottom: 8 },
  buttonQuiet: { backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  buttonText: { color: 'white', fontSize: 16, fontWeight: '600', textAlign: 'center' },
  buttonTextQuiet: { color: Colors.text, fontWeight: '400' },
  disabled: { opacity: 0.5 },
});
