import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';
import type { Place } from '../hooks/useTrailSearch';

const ICONS = { park: 'leaf-outline', state: 'map-outline', town: 'business-outline' } as const;

/** A park, state or town among search results. It opens on the map. */
export function PlaceRow({ place, onPress }: { place: Place; onPress: () => void }) {
  const { trail_count } = place;
  const trails = trail_count ? `${trail_count.toLocaleString('en-US')} ${trail_count === 1 ? 'trail' : 'trails'}` : 'No trails yet';
  return (
    <TouchableOpacity style={styles.row} onPress={onPress} accessibilityRole="link" accessibilityLabel={`${place.name}${place.detail ? `, ${place.detail}` : ''}, ${trails}, on the map`}>
      <Ionicons name={ICONS[place.kind]} size={20} color={Colors.primary} />
      <View style={styles.words}>
        <Text style={styles.name}>{place.name}</Text>
        <Text style={styles.facts}>{[place.detail, trails].filter(Boolean).join(' • ')}</Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={Colors.textSecondary} />
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 44, paddingVertical: Spacing.card, paddingHorizontal: Spacing.screen, borderBottomWidth: 1, borderBottomColor: Colors.border },
  words: { flex: 1, minWidth: 0 },
  name: { fontSize: 16, color: Colors.text, fontWeight: '600' },
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
});
