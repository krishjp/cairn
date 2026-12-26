import React from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';

/** The credit OpenStreetMap's licence asks for wherever its trails are shown, and the one USGS asks for, in its words. */
export function MapCredit() {
  return (
    <TouchableOpacity
      style={styles.credit}
      onPress={() => Linking.openURL('https://www.openstreetmap.org/copyright')}
      accessibilityRole="link"
    >
      <Text style={styles.text}>Trail data © OpenStreetMap contributors.</Text>
      <Text style={styles.text}>Map services and data available from U.S. Geological Survey, National Geospatial Program.</Text>
    </TouchableOpacity>
  );
}

/** The credit OpenFreeMap's and the terrain's tiles ask for, in the corner of the map. */
export function TileCredit() {
  const link = (label: string, url: string) => (
    <Text style={styles.link} onPress={() => Linking.openURL(url)} accessibilityRole="link">
      {label}
    </Text>
  );
  return (
    <Text style={[styles.text, styles.tiles]}>
      {link('© OpenMapTiles', 'https://www.openmaptiles.org/')} Data from{' '}
      {link('OpenStreetMap', 'https://www.openstreetmap.org/copyright')}, {link('terrain', 'https://github.com/tilezen/joerd/blob/master/docs/attribution.md')}
    </Text>
  );
}

const styles = StyleSheet.create({
  credit: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  text: { fontSize: 12, color: Colors.textSecondary, textAlign: 'center' },
  // Clear of the map's rounded corner
  tiles: { position: 'absolute', right: 0, bottom: 0, paddingLeft: 4, paddingRight: Radius.card, borderTopLeftRadius: Radius.control, fontSize: 11, lineHeight: 16, backgroundColor: 'rgba(11,13,11,0.8)' },
  link: { textDecorationLine: 'underline' },
});
