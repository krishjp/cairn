import React, { useRef, useState } from 'react';
import { GestureResponderEvent, PanResponder, Platform, StyleSheet, Text, View } from 'react-native';
import Svg, { Circle, Path, Rect } from 'react-native-svg';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { Elevation, elevationFeet, elevationWalk, METERS_PER_MILE, TrailSummary } from '../lib/sections';

const HEIGHT = 130;
const PAD = 6;
// A trail flatter than this isn't stretched to fill the chart, or bumps look like hills
const MIN_SPAN_M = 60;
const BOX_WIDTH = 140;

interface Props {
  trail: TrailSummary & { length_m: number };
  elevation: Elevation;
  /** Heights in metres at even distances, from the server. */
  profile: number[];
  /** How far along the trail's line each height is. */
  profileAt: number[];
  /** Told where on the line is being looked at. */
  onPick: (meters: number) => void;
}

/** How a hike goes up and down from start to finish, with its steep stretches shaded. */
export function ElevationProfile({ trail, elevation, profile, profileAt, onPick }: Props) {
  const [width, setWidth] = useState(0);
  const { heights, at: along, meters, gain, loss, soFar, steepness } = elevationWalk(trail, elevation, profile, profileAt);
  /** The height last touched, by index. It stays after the finger lifts. */
  const [picked, setPicked] = useState<number | null>(null);
  // For the responder, which is made once
  const latest = useRef({ width, along, onPick });
  latest.current = { width, along, onPick };
  const responder = useRef(
    (() => {
      const pick = ({ nativeEvent }: GestureResponderEvent) => {
        const { width, along, onPick } = latest.current;
        if (!width) return;
        const part = Math.min(1, Math.max(0, nativeEvent.locationX / width));
        const index = Math.round(part * (along.length - 1));
        setPicked(index);
        onPick(along[index]);
      };
      return PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: (_, { dx, dy }) => Math.abs(dx) > Math.abs(dy),
        onPanResponderGrant: pick,
        onPanResponderMove: pick,
        // A drag along the chart stays with it; one up or down scrolls the page
        onPanResponderTerminationRequest: (_, { dx, dy }) => Math.abs(dy) > Math.abs(dx),
      });
    })()
  ).current;
  const at = picked === null || picked >= heights.length ? null : picked;
  const low = Math.min(...heights);
  const high = Math.max(...heights);
  const span = Math.max(high - low, MIN_SPAN_M);
  const step = width / (heights.length - 1);
  const x = (i: number) => (i * step).toFixed(1);
  const y = (height: number) => (HEIGHT - PAD - ((height - low) / span) * (HEIGHT - 2 * PAD)).toFixed(1);
  const line = heights.map((height, i) => `${i ? 'L' : 'M'}${x(i)} ${y(height)}`).join('');
  // Uphill is positive, over the steps on either side
  const grade = (i: number) => {
    const from = Math.max(i - 1, 0);
    const to = Math.min(i + 1, heights.length - 1);
    return Math.round(((heights[to] - heights[from]) / ((to - from) * (meters / (heights.length - 1)))) * 100);
  };
  const miles = (part: number) => `${((meters * part) / METERS_PER_MILE).toFixed(1)} mi`;

  return (
    <View
      accessible
      accessibilityLabel={`Elevation: ${gain} gain, ${loss} loss, from ${elevationFeet(low)} to ${elevationFeet(high)} over ${miles(1)}`}
    >
      <View style={styles.totals}>
        <Text style={styles.total}>↗ {gain} gain</Text>
        <Text style={styles.total}>↘ {loss} loss</Text>
      </View>
      {/* Over the point touched, saying what is there */}
      <View style={styles.above}>
        {at === null ? (
          <Text style={styles.axisText}>Drag along the chart to see any point.</Text>
        ) : (
          <View style={[styles.box, { left: Math.min(Math.max(at * step - BOX_WIDTH / 2, 0), width - BOX_WIDTH) }]}>
            <Text style={styles.boxText}>Dist. {miles(at / (heights.length - 1))}</Text>
            <Text style={styles.boxText}>Elev. {elevationFeet(heights[at])}</Text>
            <Text style={styles.boxText}>Grade {grade(at)}%</Text>
            <Text style={styles.boxText}>Climbed {elevationFeet(soFar[at].up)}</Text>
          </View>
        )}
        {at !== null && <View style={[styles.stem, { left: at * step - 1 }]} />}
      </View>
      <View
        style={[styles.chart, Platform.OS === 'web' && ({ touchAction: 'pan-y', userSelect: 'none', cursor: 'crosshair' } as any)]}
        onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
        {...responder.panHandlers}
      >
        {/* Nothing inside takes the touch, so that its position is the chart's */}
        <View pointerEvents="none" style={StyleSheet.absoluteFill}>
        {width > 0 && (
          <Svg width={width} height={HEIGHT}>
            {steepness.map((steep, i) =>
              steep ? (
                <Path
                  key={i}
                  d={`M${x(i)} ${HEIGHT}L${x(i)} ${y(heights[i])}L${x(i + 1)} ${y(heights[i + 1])}L${x(i + 1)} ${HEIGHT}Z`}
                  fill={steep === 2 ? Colors.error : Colors.primary}
                  fillOpacity={steep === 2 ? 0.45 : 0.25}
                />
              ) : null
            )}
            <Rect x={0} y={HEIGHT - 1} width={width} height={1} fill={Colors.border} />
            <Path d={line} stroke={Colors.text} strokeWidth={2} fill="none" />
            {at !== null && (
              <>
                <Rect x={Number(x(at)) - 1} y={0} width={2} height={HEIGHT} fill={Colors.text} />
                <Circle cx={x(at)} cy={y(heights[at])} r={5} fill={Colors.primary} stroke={Colors.text} strokeWidth={2} />
              </>
            )}
          </Svg>
        )}
        <Text style={[styles.height, styles.highest]}>{elevationFeet(high)}</Text>
        <Text style={[styles.height, styles.lowest]}>{elevationFeet(low)}</Text>
        </View>
      </View>
      <View style={styles.axis}>
        <Text style={styles.axisText}>0 mi</Text>
        <Text style={styles.axisText}>{miles(0.5)}</Text>
        <Text style={styles.axisText}>{miles(1)}</Text>
      </View>
      <View style={styles.key}>
        <View style={[styles.swatch, { backgroundColor: Colors.primary, opacity: 0.5 }]} />
        <Text style={styles.axisText}>Hilly (8%+)</Text>
        <View style={[styles.swatch, { backgroundColor: Colors.error, opacity: 0.7 }]} />
        <Text style={styles.axisText}>Steep (15%+)</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  totals: { flexDirection: 'row', flexWrap: 'wrap', gap: 20, marginBottom: 10 },
  total: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  above: { height: 92, justifyContent: 'flex-end' },
  box: { position: 'absolute', bottom: 8, width: BOX_WIDTH, paddingVertical: 8, paddingHorizontal: 12, borderRadius: Radius.control, backgroundColor: Colors.text },
  boxText: { color: Colors.background, fontSize: 13, fontWeight: '600', lineHeight: 18 },
  stem: { position: 'absolute', bottom: 0, width: 2, height: 8, backgroundColor: Colors.text },
  chart: { height: HEIGHT, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, overflow: 'hidden' },
  height: { position: 'absolute', right: 8, paddingHorizontal: 4, borderRadius: 4, backgroundColor: Colors.surfaceSecondary, color: Colors.textSecondary, fontSize: 12 },
  highest: { top: 6 },
  lowest: { bottom: 6 },
  axis: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 6 },
  axisText: { color: Colors.textSecondary, fontSize: 12 },
  key: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 8 },
  swatch: { width: 10, height: 10, borderRadius: 2, marginLeft: 4 },
});
