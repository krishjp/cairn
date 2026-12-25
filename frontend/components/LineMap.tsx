import React, { useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import type { LinePoint, MapRoute, TrailMapProps } from '../lib/trailMap';
import { TileCredit } from './MapCredit';

interface Props {
  line: LinePoint[];
  height?: number;
  /** Several lines to show together. */
  routes?: MapRoute[];
  /** Round off the corners, for a recording. */
  smooth?: boolean;
}

/** A whole route on a map, only to look at. */
export function LineMap({ line, height = 260, routes, smooth }: Props) {
  // Loaded when first shown, as PartMap does: it is missing from Expo Go
  const [TrailMap, setTrailMap] = useState<React.ComponentType<TrailMapProps> | null>(null);
  const [hasFailed, setHasFailed] = useState(false);
  useEffect(() => {
    let isCurrent = true;
    import('./TrailMap')
      .then((module) => isCurrent && setTrailMap(() => module.default))
      .catch(() => isCurrent && setHasFailed(true));
    return () => {
      isCurrent = false;
    };
  }, []);
  const places = useMemo(() => [], []);

  if (hasFailed) return <Text style={styles.failed}>The map can't be shown right now.</Text>;
  return (
    <View style={[styles.map, { height }]}>
      {TrailMap ? (
        <TrailMap
          line={line}
          routes={routes}
          smooth={smooth}
          places={places}
          start={0}
          end={line[line.length - 1][2]}
          onTap={() => null}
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
