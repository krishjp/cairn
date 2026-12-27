import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from './PageScroll';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { HEADING_SCALE, Spacing } from '../constants/Layout';
import { formatMile, formatMiles } from '../lib/format';
import { goBack } from '../lib/navigation';
import type { SavedTrail } from '../lib/offline/saved';
import { pageFacts } from '../lib/sections';
import { LineMap } from './LineMap';
import { SaveOffline } from './SaveOffline';
import { SCROLL_EDGES, Screen } from './Screen';
import { StartHike } from './StartHike';
import { ShareTrail } from './ShareTrail';
import { ACTIONS_HEIGHT, TrailActions } from './TrailActions';
import { TrailNotices } from './TrailNotices';

/** A trail as it was saved, for when it can't be loaded. */
export function SavedTrailView({ saved }: { saved: SavedTrail }) {
  const insets = useSafeAreaInsets();
  const { trail, line, points } = saved;
  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + ACTIONS_HEIGHT }]}>
        <TouchableOpacity style={styles.back} onPress={goBack} accessibilityRole="button" accessibilityLabel="Go back">
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        <Text style={styles.name} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{trail.name}</Text>
        <Text style={styles.sub}>
          {trail.planned ? `imported route • ${formatMiles(trail.length_m)}` : `saved copy from ${new Date(saved.savedAt).toLocaleDateString()}${pageFacts(trail).map((fact) => ` • ${fact}`).join('')}`}
        </Text>
        <TrailNotices notices={trail.notices ?? []} isOpen />
        {line.length > 1 && <LineMap line={line} places={points} tiles={saved.tiles} height={360} />}
        {points.length > 0 && (
          <View style={styles.places}>
            <Text style={styles.heading} accessibilityRole="header">along the way</Text>
            {points.map((point) => (
              <View key={point.id} style={styles.place}>
                <Text style={styles.placeName}>{point.name}</Text>
                <Text style={styles.placeFacts}>{point.kind} • {formatMile(point.distance_m)}</Text>
              </View>
            ))}
          </View>
        )}
        {trail.planned && (
          <Text style={styles.hint}>Once you've hiked it, record or upload the hike and name it to suggest it as a trail.</Text>
        )}
      </PageScroll>
      <TrailActions>
        <SaveOffline trail={trail} onRemoved={goBack} />
        <ShareTrail id={saved.id} name={trail.name} />
        <StartHike trail={trail} drawn={saved} />
      </TrailActions>
    </Screen>
  );
}

const styles = StyleSheet.create({
  content: { paddingHorizontal: Spacing.screen },
  back: { width: 44, height: 44, justifyContent: 'center' },
  name: { color: Colors.text, fontSize: 28, fontWeight: '300', letterSpacing: -0.5 },
  sub: { color: Colors.primary, fontSize: 14, fontStyle: 'italic', marginTop: 4, marginBottom: 16 },
  hint: { color: Colors.textSecondary, fontSize: 14, textAlign: 'center', marginBottom: 16 },
  places: { marginBottom: Spacing.section },
  heading: { color: Colors.text, fontSize: 16, fontWeight: '700', marginBottom: 8 },
  place: { paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: Colors.border },
  placeName: { color: Colors.text, fontSize: 16 },
  placeFacts: { color: Colors.textSecondary, fontSize: 13, marginTop: 2 },
});
