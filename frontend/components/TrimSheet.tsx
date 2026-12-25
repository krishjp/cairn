import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Modal, PanResponder, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { formatMiles } from '../lib/format';
import { metersBetween, stepIndex, trackStats } from '../lib/recorder/export';
import type { StoredPoint } from '../lib/recorder/store';
import { clock, formatElapsed } from '../lib/recorder/summary';
import type { LinePoint, TrailMapProps } from '../lib/trailMap';
import { TileCredit } from './MapCredit';

/** More than enough to draw, and quick to redraw while dragging. */
const MAP_POINTS = 1500;
const STEP_MS = 60_000;

interface Props {
  /** Everything recorded. Trimming only chooses which stretch of it counts. */
  points: StoredPoint[];
  from: number | null;
  to: number | null;
  isTrimmed: boolean;
  onSave: (from: number | null, to: number | null) => void;
  onCancel: () => void;
}

/** Choose where the hike starts and ends on a finished recording. */
export function TrimSheet({ points, from, to, isTrimmed, onSave, onCancel }: Props) {
  // A Modal is a window of its own, where SafeAreaView doesn't learn the insets
  const insets = useSafeAreaInsets();
  const last = points.length - 1;
  const [start, setStart] = useState(() => (from === null ? 0 : Math.max(0, points.findIndex((p) => p.t >= from))));
  const [end, setEnd] = useState(() => {
    const after = to === null ? -1 : points.findIndex((p) => p.t > to);
    return after === -1 ? last : Math.max(after - 1, 1);
  });
  const [isDragging, setIsDragging] = useState(false);

  // Distance from the beginning to each point, not counting gaps
  const along = useMemo(() => {
    const total = [0];
    for (let i = 1; i < points.length; i++) {
      total.push(total[i - 1] + (points[i - 1].segment === points[i].segment ? metersBetween(points[i - 1], points[i]) : 0));
    }
    return total;
  }, [points]);
  const stats = useMemo(() => trackStats(points.slice(start, end + 1)), [points, start, end]);
  const describe = (i: number) => (i === 0 ? `${clock(points[i].t)}, where you set out` : `${clock(points[i].t)}, ${formatMiles(along[i])} in`);

  return (
    <Modal visible animationType="slide" onRequestClose={onCancel}>
      <View style={[styles.screen, { paddingTop: insets.top, paddingBottom: insets.bottom, paddingLeft: insets.left, paddingRight: insets.right }]}>
        <ScrollView contentContainerStyle={styles.content} scrollEnabled={!isDragging}>
          <Text style={styles.word} accessibilityRole="header">trim</Text>
          <Text style={styles.sub}>Choose where the hike starts and ends. Nothing is deleted, and you can bring it all back.</Text>
          <TrimMap points={points} along={along} start={start} end={end} />
          <Text style={styles.total} aria-live="polite">
            {formatElapsed(stats.hikingMs)} · {stats.meters > 0 ? formatMiles(stats.meters) : '0.0 mi'}
          </Text>
          <RangeControl
            label="Start"
            index={start}
            last={last}
            text={describe(start)}
            onDrag={setIsDragging}
            onChange={(i) => setStart(Math.min(i, end - 1))}
            onStep={(direction) => setStart((i) => Math.min(stepIndex(points, i, direction * STEP_MS), end - 1))}
          />
          <RangeControl
            label="End"
            index={end}
            last={last}
            text={describe(end)}
            onDrag={setIsDragging}
            onChange={(i) => setEnd(Math.max(i, start + 1))}
            onStep={(direction) => setEnd((i) => Math.max(stepIndex(points, i, direction * STEP_MS), start + 1))}
          />
          <Action
            label="Save"
            onPress={() => (start === 0 && end === last ? onSave(null, null) : onSave(points[start].t, points[end].t))}
          />
          {isTrimmed && <Action quiet label="Restore full track" onPress={() => onSave(null, null)} />}
          <Action quiet label="Cancel" onPress={onCancel} />
        </ScrollView>
      </View>
    </Modal>
  );
}

function TrimMap({ points, along, start, end }: { points: StoredPoint[]; along: number[]; start: number; end: number }) {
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

  const line = useMemo(() => {
    const step = Math.max(1, Math.ceil(points.length / MAP_POINTS));
    // Both sides of a pause are kept, so that the map can leave it blank
    const isEdge = (i: number) => points[i - 1]?.segment !== points[i].segment || points[i + 1]?.segment !== points[i].segment;
    return points.flatMap((p, i): LinePoint[] => (i % step === 0 || isEdge(i) ? [[p.lon, p.lat, along[i]]] : []));
  }, [points, along]);
  const places = useMemo(() => [], []);

  if (hasFailed) return <Text style={styles.sub}>The map can't be shown right now. You can still trim with the sliders.</Text>;
  return (
    <View style={styles.map}>
      {TrailMap ? (
        <TrailMap
          line={line}
          places={places}
          start={along[start]}
          end={along[end]}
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

interface RangeProps {
  label: string;
  index: number;
  last: number;
  text: string;
  onChange: (index: number) => void;
  onStep: (direction: 1 | -1) => void;
  onDrag: (isDragging: boolean) => void;
}

/** A slider with a step button on each side. */
function RangeControl(props: RangeProps) {
  const { label, index, last, text } = props;
  const width = useRef(1);
  const origin = useRef(0);
  // The responder is made once, so it reads the latest props from here
  const latest = useRef(props);
  latest.current = props;
  const [pan] = useState(() => {
    const at = (position: number) => Math.round(Math.min(1, Math.max(0, position)) * latest.current.last);
    return PanResponder.create({
      onStartShouldSetPanResponder: () => true,
      onPanResponderTerminationRequest: () => false,
      onPanResponderGrant: (event) => {
        latest.current.onDrag(true);
        origin.current = event.nativeEvent.locationX / width.current;
        latest.current.onChange(at(origin.current));
      },
      onPanResponderMove: (_, gesture) => latest.current.onChange(at(origin.current + gesture.dx / width.current)),
      onPanResponderRelease: () => latest.current.onDrag(false),
      onPanResponderTerminate: () => latest.current.onDrag(false),
    });
  });

  return (
    <View style={styles.control}>
      <Text style={styles.label}>
        {label} <Text style={styles.sub}>{text}</Text>
      </Text>
      <View style={styles.sliderRow}>
        <Step label={`${label} one minute earlier`} text="−1 min" onPress={() => props.onStep(-1)} />
        <View
          style={styles.slider}
          onLayout={(e) => (width.current = e.nativeEvent.layout.width || 1)}
          {...pan.panHandlers}
          accessible
          accessibilityRole="adjustable"
          accessibilityLabel={`${label} of the hike`}
          accessibilityValue={{ text }}
          accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]}
          onAccessibilityAction={(e) => props.onStep(e.nativeEvent.actionName === 'increment' ? 1 : -1)}
        >
          {/* Touches go to the bar itself, so their position is measured from its edge */}
          <View style={styles.bar} pointerEvents="none" />
          <View style={[styles.thumb, { left: `${(index / last) * 100}%` }]} pointerEvents="none" />
        </View>
        <Step label={`${label} one minute later`} text="+1 min" onPress={() => props.onStep(1)} />
      </View>
    </View>
  );
}

function Step({ label, text, onPress }: { label: string; text: string; onPress: () => void }) {
  return (
    <TouchableOpacity style={styles.step} onPress={onPress} accessibilityRole="button" accessibilityLabel={label}>
      <Text style={styles.label}>{text}</Text>
    </TouchableOpacity>
  );
}

function Action({ label, onPress, quiet }: { label: string; onPress: () => void; quiet?: boolean }) {
  return (
    <TouchableOpacity style={[styles.action, quiet && styles.actionQuiet]} onPress={onPress} accessibilityRole="button">
      <Text style={[styles.actionText, quiet && styles.actionTextQuiet]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: Colors.background },
  content: { padding: Spacing.screen, gap: Spacing.gap, width: '100%', maxWidth: 760, alignSelf: 'center' },
  word: { fontSize: 40, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  sub: { color: Colors.textSecondary, fontSize: 14, fontWeight: '400', lineHeight: 20 },
  map: { height: 260, borderRadius: Radius.card, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.surface, overflow: 'hidden' },
  loading: { flex: 1 },
  total: { color: Colors.text, fontSize: 20, fontWeight: '700' },
  control: { gap: 4 },
  label: { color: Colors.text, fontSize: 14, fontWeight: '600' },
  sliderRow: { flexDirection: 'row', alignItems: 'center', gap: Spacing.gap },
  step: { minWidth: 56, height: 44, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  // Room on both sides for the thumb at either end
  slider: { flex: 1, height: 44, justifyContent: 'center', marginHorizontal: 10 },
  bar: { height: 4, backgroundColor: Colors.border },
  thumb: { position: 'absolute', width: 24, height: 24, marginLeft: -12, borderRadius: 12, backgroundColor: Colors.primary },
  action: { minHeight: 48, borderRadius: Radius.control, backgroundColor: Colors.primary, alignItems: 'center', justifyContent: 'center' },
  actionQuiet: { backgroundColor: Colors.surfaceSecondary },
  actionText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '700' },
  actionTextQuiet: { color: Colors.text },
});
