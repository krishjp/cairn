import React, { useState } from 'react';
import { StyleSheet, Text, TextInput, TouchableOpacity } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useFocusBorder } from '../hooks/useFocusBorder';
import { Sheet, SheetButton, sheetStyles } from './Sheet';

const WORD = 'DELETE';

interface Props {
  onClose: () => void;
  /** Rejects with the reason when the account couldn't be deleted. */
  onDelete: () => Promise<void>;
}

/** Says exactly what goes, and asks for the word to be typed before anything does. */
export function DeleteAccountSheet({ onClose, onDelete }: Props) {
  const [typed, setTyped] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const { focusStyle, focusProps } = useFocusBorder();
  const isConfirmed = typed.trim() === WORD;

  const remove = async () => {
    setIsBusy(true);
    setError(null);
    try {
      await onDelete();
    } catch (e: any) {
      setError(e.message);
      setIsBusy(false);
    }
  };

  return (
    <Sheet visible title="Delete account" onClose={onClose}>
      <Text style={styles.text}>This permanently removes your account and everything that belongs to it:</Text>
      <Text style={styles.text}>
        • your profile{'\n'}• your hikes and their tracks{'\n'}• your ratings, reviews and comparisons{'\n'}• who you follow and who follows
        you{'\n'}• your bookmarks
      </Text>
      <Text style={styles.text}>
        It can't be undone. Recordings saved on a phone stay on that phone until you delete them there.
      </Text>
      <Text style={sheetStyles.sub}>Type {WORD} to confirm.</Text>
      <TextInput
        style={[styles.input, focusStyle, { outlineStyle: 'none' } as any]}
        {...focusProps}
        value={typed}
        onChangeText={setTyped}
        autoCapitalize="characters"
        autoCorrect={false}
        accessibilityLabel={`Type ${WORD} to confirm`}
      />
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <TouchableOpacity
        style={[styles.delete, (!isConfirmed || isBusy) && styles.disabled]}
        onPress={remove}
        disabled={!isConfirmed || isBusy}
        accessibilityRole="button"
      >
        <Text style={styles.deleteText}>{isBusy ? 'Deleting...' : 'Delete my account'}</Text>
      </TouchableOpacity>
      <SheetButton quiet label="Cancel" onPress={onClose} disabled={isBusy} />
    </Sheet>
  );
}

const styles = StyleSheet.create({
  text: { color: Colors.text, fontSize: 14, lineHeight: 22, marginBottom: 12 },
  input: { color: Colors.text, fontSize: 16, height: 48, paddingHorizontal: 12, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control, marginBottom: 16 },
  delete: { minHeight: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.error, borderRadius: Radius.control, marginBottom: 8 },
  deleteText: { color: Colors.error, fontSize: 16, fontWeight: '600' },
  disabled: { opacity: 0.5 },
});
