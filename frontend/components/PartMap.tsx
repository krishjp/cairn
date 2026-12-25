import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Bounds, coordinateAt, findTapped, placesIn, TrailMapProps } from '../lib/trailMap';
import type { TrailPoint } from '../lib/sections';
import { TileCredit } from './MapCredit';
import { Radius } from '../constants/Layout';

type End = 'start' | 'end';

interface Props extends Pick<TrailMapProps, 'line' | 'places' | 'start' | 'end'> {
  /** The end being chosen. With null, both are, and a stray tap must not move them. */
  picking: End | null;
  onPick: (meters: number, name?: string) => void;
  /** Rows for the places on screen. */
  children: (visible: TrailPoint[]) => React.ReactNode;
}

/**
 * Choosing the start and end on a map: move it to the right area, then pick from the places
 * in view, or tap the trail itself. An extra: the full list has to be enough on its own.
 */
export function PartMap({ line, places, start, end, picking, onPick, children }: Props) {
  // Loaded when first shown: it is large on the web, and missing from Expo Go
  const [TrailMap, setTrailMap] = useState<React.ComponentType<TrailMapProps> | null>(null);
  const [hasFailed, setHasFailed] = useState(false);
  const [view, setView] = useState<Bounds | null>(null);
  const [isTooFar, setIsTooFar] = useState(false);

  useEffect(() => {
    let isCurrent = true;
    import('./TrailMap')
      .then((module) => isCurrent && setTrailMap(() => module.default))
      .catch(() => isCurrent && setHasFailed(true));
    return () => {
      isCurrent = false;
    };
  }, []);

  const list = useRef<ScrollView>(null);
  // Other places, so back to the first of them
  useEffect(() => list.current?.scrollTo({ y: 0, animated: false }), [view, picking]);

  if (hasFailed) return <Text style={styles.hint}>The map can't be shown right now. You can still choose without it.</Text>;

  const tap: TrailMapProps['onTap'] = (lngLat, zoom) => {
    if (!picking) return null;
    const tapped = findTapped(line, places, lngLat, zoom, picking === 'start' ? end : start);
    setIsTooFar(!tapped);
    if (tapped?.isUnclear) return coordinateAt(line, tapped.meters);
    if (tapped) onPick(tapped.meters, tapped.name);
    return null;
  };

  const visible = view ? placesIn(view, line, places) : places;
  const hint = !picking
    ? 'To change one, choose Start or End.'
    : isTooFar
      ? 'Tap closer to the trail.'
      : `Find the area, then choose your ${picking}.`;

  return (
    <View>
      <Text style={styles.hint} aria-live="polite">{hint}</Text>
      <View style={styles.map}>
        {TrailMap ? (
          <TrailMap line={line} places={places} start={start} end={end} onTap={tap} onView={setView} onFail={() => setHasFailed(true)} />
        ) : (
          <ActivityIndicator color={Colors.primary} style={styles.loading} accessibilityLabel="Loading" />
        )}
        <TileCredit />
      </View>
      {picking && (
        // Scrolls by itself, so the map stays in sight
        <ScrollView ref={list} style={styles.places} nestedScrollEnabled keyboardShouldPersistTaps="handled">
          {visible.length > 0 ? children(visible) : <Text style={styles.empty}>No named places here. Tap the trail to choose a spot.</Text>}
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  hint: { fontSize: 14, color: Colors.textSecondary, lineHeight: 20, marginBottom: 8 },
  map: { height: 240, borderRadius: Radius.card, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.surface, overflow: 'hidden' },
  loading: { flex: 1 },
  // Four rows, the last one cut off to show that there is more
  places: { height: 200 },
  empty: { textAlign: 'center', color: Colors.textSecondary, fontStyle: 'italic', marginVertical: 20 },
});
