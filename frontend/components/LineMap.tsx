import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Platform, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { type LinePoint, type LngLat, type MapRoute, tappedPin, type TrailMapProps } from '../lib/trailMap';
import type { TrailPoint } from '../lib/sections';
import { TileCredit } from './MapCredit';

interface Props {
  line: LinePoint[];
  height?: number;
  /** Several lines to show together. */
  routes?: MapRoute[];
  /** Round off the corners, for a recording. */
  smooth?: boolean;
  /** Named places to mark. */
  places?: TrailPoint[];
  /** For a saved trail: the address its map was saved from. */
  tiles?: string;
  /** Metres along the line of a point to mark. */
  spot?: number | null;
  /** Where photos were taken, and what tapping one of those dots does. */
  pins?: LngLat[];
  onPin?: (index: number) => void;
  /** Metres along the line of a stretch to pick out. The map opens on it. */
  part?: [number, number] | null;
}

const NO_PLACES: TrailPoint[] = [];
/** Longer than the slide between pages. */
const COVERED_AFTER_MS = 800;

/** A whole route on a map, only to look at. */
export function LineMap({ line, height = 260, routes, smooth, places = NO_PLACES, tiles, spot, pins, onPin, part }: Props) {
  // Loaded when first shown, as PartMap does: it is missing from Expo Go
  const [TrailMap, setTrailMap] = useState<React.ComponentType<TrailMapProps> | null>(null);
  const [hasFailed, setHasFailed] = useState(false);
  // A map is large, so a page under others lets its own go. Once the next page has slid over it
  const [isCovered, setIsCovered] = useState(false);
  const covering = useRef<ReturnType<typeof setTimeout>>(undefined);
  useFocusEffect(
    useCallback(() => {
      clearTimeout(covering.current);
      setIsCovered(false);
      return () => {
        if (Platform.OS !== 'web') covering.current = setTimeout(() => setIsCovered(true), COVERED_AFTER_MS);
      };
    }, [])
  );
  useEffect(() => () => clearTimeout(covering.current), []);
  useEffect(() => {
    let isCurrent = true;
    import('./TrailMap')
      .then((module) => isCurrent && setTrailMap(() => module.default))
      .catch(() => isCurrent && setHasFailed(true));
    return () => {
      isCurrent = false;
    };
  }, []);

  if (hasFailed) return <Text style={styles.failed}>The map can't be shown right now.</Text>;
  return (
    <View style={[styles.map, { height }]}>
      {TrailMap && !isCovered ? (
        <TrailMap
          line={line}
          routes={routes}
          smooth={smooth}
          places={places}
          tiles={tiles}
          start={part ? part[0] : 0}
          end={part ? part[1] : line[line.length - 1][2]}
          spot={spot}
          pins={pins}
          onTap={(tap, zoom) => {
            const pin = pins ? tappedPin(pins, tap, zoom) : null;
            if (pin !== null) onPin?.(pin);
            return null;
          }}
          onView={() => {}}
          onFail={() => setHasFailed(true)}
        />
      ) : (
        <ActivityIndicator color={Colors.primary} style={styles.loading} accessibilityLabel="Loading" />
      )}
      <TileCredit />
    </View>
  );
}

const styles = StyleSheet.create({
  map: { borderRadius: Radius.control, overflow: 'hidden', backgroundColor: Colors.surfaceSecondary, marginBottom: 16 },
  loading: { flex: 1 },
  failed: { color: Colors.textSecondary, fontSize: 14, marginBottom: 16 },
});
