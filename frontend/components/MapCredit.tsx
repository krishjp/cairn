import React from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity } from 'react-native';
import { Colors } from '../constants/Colors';

/** The credit OpenStreetMap's licence asks for wherever its trails are shown. */
export function MapCredit() {
  return (
    <TouchableOpacity
      style={styles.credit}
      onPress={() => Linking.openURL('https://www.openstreetmap.org/copyright')}
      accessibilityRole="link"
    >
      <Text style={styles.text}>Trail data © OpenStreetMap contributors</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  credit: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  text: { fontSize: 12, color: Colors.textSecondary },
});
