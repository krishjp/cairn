import React, { useRef, useState } from 'react';
import { GestureResponderEvent, PanResponder, Platform, StyleSheet, Text, View } from 'react-native';
import Svg, { Circle, Path, Rect } from 'react-native-svg';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { Elevation, elevationFeet, elevationWalk, METERS_PER_MILE, TrailSummary } from '../lib/sections';

const HEIGHT = 180;
// The line's colours are bright, to stand out on the ground under it
const FLAT = '#6EE07A';
const HILLY = '#FFB300';
const STEEP = '#FF5A36';
// Gentle, hilly and steep
const LINE = [FLAT, HILLY, STEEP];
const GROUND = '#1E3D23';
const PAD = 6;
// A trail flatter than this isn't stretched to fill the chart, or bumps look like hills
const MIN_SPAN_M = 60;
const BOX_WIDTH = 132;
const HOLD_MS = 180;
const ALONG_PX = 6;

interface Props {
  trail: TrailSummary & { length_m: number };
  elevation: Elevation;
  /** Heights in metres at even distances, from the server. */
  profile: number[];
  /** How far along the trail's line each height is. */
  profileAt: number[];
  /** Told where on the line is being looked at, and null once it no longer is. */
  onPick: (meters: number | null) => void;
  /** Told while the chart has the finger, so that the page can stop scrolling. */
  onHold: (isHeld: boolean) => void;
  /** How far into the walk the hiker is, from 0 to 1, while they are on it. */
  here?: number;
}

/** How a hike goes up and down from start to finish, with its steep stretches shaded. */
export function ElevationProfile({ trail, elevation, profile, profileAt, onPick, onHold, here }: Props) {
  const [width, setWidth] = useState(0);
  const { heights, at: along, meters, gain, loss, soFar, steepness } = elevationWalk(trail, elevation, profile, profileAt);
  /** The height being touched, by index. */
  const [picked, setPicked] = useState<number | null>(null);
  // For the responder, which is made once
  const latest = useRef({ width, along, onPick, onHold });
  latest.current = { width, along, onPick, onHold };
  // The chart keeps the finger once it has rested on it or moved along it
  const isHeld = useRef(false);
  const resting = useRef<ReturnType<typeof setTimeout>>(undefined);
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
      const hold = () => {
        clearTimeout(resting.current);
        if (isHeld.current) return;
        isHeld.current = true;
        latest.current.onHold(true);
      };
      const letGo = () => {
        clearTimeout(resting.current);
        if (isHeld.current) latest.current.onHold(false);
        isHeld.current = false;
        setPicked(null);
        latest.current.onPick(null);
      };
      return PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: (_, { dx, dy }) => Math.abs(dx) > Math.abs(dy),
        onPanResponderGrant: (event) => {
          pick(event);
          resting.current = setTimeout(hold, HOLD_MS);
        },
        onPanResponderMove: (event, { dx, dy }) => {
          pick(event);
          if (Math.abs(dx) > ALONG_PX && Math.abs(dx) > Math.abs(dy)) hold();
        },
        onPanResponderRelease: letGo,
        onPanResponderTerminate: letGo,
        // Until the chart holds the finger, a drag up or down scrolls the page
        onPanResponderTerminationRequest: (_, { dx, dy }) => !isHeld.current && Math.abs(dy) > Math.abs(dx),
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
      <View
        style={[styles.chart, Platform.OS === 'web' && ({ touchAction: 'pan-y', userSelect: 'none', cursor: 'crosshair' } as any)]}
        onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
        {...responder.panHandlers}
      >
        {/* Nothing inside takes the touch, so that its position is the chart's */}
        <View pointerEvents="none" style={StyleSheet.absoluteFill}>
        {width > 0 && (
          <Svg width={width} height={HEIGHT}>
            {/* One quiet ground, so only the line says how steep it is */}
            <Path d={`${heights.map((height, i) => `${i ? 'L' : 'M'}${x(i)} ${y(height)}`).join('')}L${width} ${HEIGHT}L0 ${HEIGHT}Z`} fill={GROUND} />
            {LINE.map((colour, grade) => (
              <Path
                key={colour}
                d={steepness.map((steep, i) => (steep === grade ? `M${x(i)} ${y(heights[i])}L${x(i + 1)} ${y(heights[i + 1])}` : '')).join('')}
                stroke={colour}
                strokeWidth={3}
                strokeLinecap="round"
                fill="none"
              />
            ))}
            <Rect x={0} y={HEIGHT - 1} width={width} height={1} fill={Colors.border} />
            {here !== undefined && (
              <Circle cx={x(Math.round(here * (heights.length - 1)))} cy={y(heights[Math.round(here * (heights.length - 1))])} r={7} fill="#FFB300" stroke={Colors.text} strokeWidth={3} />
            )}
            {at !== null && (
              <>
                <Rect x={Number(x(at)) - 1} y={0} width={2} height={HEIGHT} fill={Colors.text} />
                <Circle cx={x(at)} cy={y(heights[at])} r={5} fill={LINE[steepness[Math.min(at, steepness.length - 1)]]} stroke={Colors.text} strokeWidth={2} />
              </>
            )}
          </Svg>
        )}
        <Text style={[styles.height, styles.highest]}>{elevationFeet(high)}</Text>
        <Text style={[styles.height, styles.lowest]}>{elevationFeet(low)}</Text>
        {/* What is at the point touched, in the corner away from the finger, so the map stays in view */}
        {at !== null && (
          <View style={[styles.box, at > heights.length / 2 ? { left: 6 } : { right: 6 }]}>
            <Text style={styles.boxText}>Dist. {miles(at / (heights.length - 1))}</Text>
            <Text style={styles.boxText}>Elev. {elevationFeet(heights[at])}</Text>
            <Text style={styles.boxText}>Grade {grade(at)}%</Text>
            <Text style={styles.boxText}>Climbed {elevationFeet(soFar[at].up)}</Text>
          </View>
        )}
        </View>
      </View>
      <View style={styles.axis}>
        <Text style={styles.axisText}>0 mi</Text>
        <Text style={styles.axisText}>{miles(0.5)}</Text>
        <Text style={styles.axisText}>{miles(1)}</Text>
      </View>
      <View style={styles.key}>
        <View style={[styles.swatch, { backgroundColor: FLAT }]} />
        <Text style={styles.axisText}>Gentle</Text>
        <View style={[styles.swatch, { backgroundColor: HILLY }]} />
        <Text style={styles.axisText}>Hilly (8%+)</Text>
        <View style={[styles.swatch, { backgroundColor: STEEP }]} />
        <Text style={styles.axisText}>Steep (15%+)</Text>
      </View>
      <Text style={[styles.axisText, styles.hint]}>Touch and drag along the chart to see any point.</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  totals: { flexDirection: 'row', flexWrap: 'wrap', gap: 20, marginBottom: 10 },
  total: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  box: { position: 'absolute', top: 6, width: BOX_WIDTH, paddingVertical: 6, paddingHorizontal: 10, borderRadius: Radius.control, backgroundColor: Colors.text },
  boxText: { color: Colors.background, fontSize: 13, fontWeight: '600', lineHeight: 18 },
  chart: { height: HEIGHT, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, overflow: 'hidden' },
  height: { position: 'absolute', right: 8, paddingHorizontal: 4, borderRadius: 4, backgroundColor: Colors.surfaceSecondary, color: Colors.textSecondary, fontSize: 12 },
  highest: { top: 6 },
  lowest: { bottom: 6 },
  axis: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 6 },
  axisText: { color: Colors.textSecondary, fontSize: 12 },
  key: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 8 },
  hint: { marginTop: 6 },
  swatch: { width: 10, height: 10, borderRadius: 2, marginLeft: 4 },
});
