import React from 'react';
import { StyleSheet, Text, TextInput } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useFocusBorder } from '../hooks/useFocusBorder';

/** A labelled line of text on an admin's card. */
export function ReviewField({ label, value, onChange, maxLength, placeholder, isLong, isPlain }: { label: string; value: string; onChange: (text: string) => void; maxLength: number; placeholder?: string; /** For more than a line of text */ isLong?: boolean; /** For links and dates, which phones shouldn't correct */ isPlain?: boolean }) {
  const { focusStyle, focusProps } = useFocusBorder();
  return (
    <>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        style={[styles.input, isLong && styles.long, focusStyle, { outlineStyle: 'none' } as any]}
        {...focusProps}
        value={value}
        onChangeText={onChange}
        maxLength={maxLength}
        placeholder={placeholder}
        multiline={isLong}
        autoCapitalize={isPlain ? 'none' : undefined}
        autoCorrect={isPlain ? false : undefined}
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={label}
      />
    </>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 6 },
  long: { minHeight: 120, paddingVertical: 12, lineHeight: 22, textAlignVertical: 'top' },
  input: { minHeight: 48, marginBottom: 16, paddingHorizontal: 12, fontSize: 16, color: Colors.text, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
});
