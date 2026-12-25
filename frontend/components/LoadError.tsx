import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';

/** Says that something couldn't be loaded, so it isn't mistaken for having nothing. */
export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <View style={styles.box}>
      <Text style={styles.message}>{message}</Text>
      <TouchableOpacity onPress={onRetry} style={styles.button} accessibilityRole="button">
        <Text style={styles.retry}>Try again</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: 'center', marginTop: 8 },
  message: { color: Colors.textSecondary, fontSize: 14, textAlign: 'center' },
  button: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 12 },
  retry: { color: Colors.primary, fontSize: 16, fontWeight: '600' },
});
