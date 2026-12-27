import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppState, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import * as Location from 'expo-location';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { BUTTON_TEXT, HEADING_SCALE, Radius, Spacing } from '../constants/Layout';
import { formatMiles } from '../lib/format';
import { goBack } from '../lib/navigation';
import { readSaved } from '../lib/offline/saved';
import { climbed, follow, isOffSince, type Position, START, startsAtEnd, walkOf } from '../lib/recorder/guide';
import type { Guide } from '../lib/recorder/guideData';
import type { StoredPoint } from '../lib/recorder/store';
import { formatElapsed, type RecordingState } from '../lib/recorder/summary';
import { getStore } from '../lib/recorder/task';
import { elevationFeet, elevationWalk, METERS_PER_MILE } from '../lib/sections';
import type { LngLat } from '../lib/trailMap';
import { ElevationProfile } from './ElevationProfile';
import { LiveMap } from './LiveMap';

interface Props {
  sessionId: number;
  state: RecordingState;
  /** How many points are saved, which says when to read the new ones. */
  points: number;
  time: number;
  meters: number;
  movingMs: number;
  /** What the hiker should know: a pause, a gap, a lost signal or a problem saving. */
  notice: string | null;
  isBusy: boolean;
  onPause: () => void;
  onResume: () => void;
  onFinish: () => void;
  onDiscard: () => void;
}

function readGuide(sessionId: number): Guide | null {
  try {
    const text = getStore().guide(sessionId);
    return text ? JSON.parse(text) : null;
  } catch (e) {
    console.error('Could not read the trail of this hike:', e);
    return null;
  }
}

/** Where the phone is now, while this screen is being looked at. The saved track is left to the recorder. */
function useHere(): Position | null {
  const [here, setHere] = useState<Position | null>(null);
  useFocusEffect(
    useCallback(() => {
      let watch: Location.LocationSubscription | null = null;
      let isCurrent = true;
      let asked = 0;
      const update = async (appState: string) => {
        const mine = ++asked;
        watch?.remove();
        watch = null;
        if (appState !== 'active') return;
        const next = await Location.watchPositionAsync(
          { accuracy: Location.Accuracy.High, distanceInterval: 2, timeInterval: 2000 },
          ({ coords, timestamp }) => setHere({ lat: coords.latitude, lon: coords.longitude, acc: coords.accuracy, t: timestamp })
        ).catch(() => null);
        if (!isCurrent || mine !== asked) next?.remove();
        else watch = next;
      };
      update(AppState.currentState);
      const subscription = AppState.addEventListener('change', update);
      return () => {
        isCurrent = false;
        watch?.remove();
        subscription.remove();
      };
    }, [])
  );
  return here;
}

const milesText = (meters: number) => (meters > 0 ? formatMiles(meters) : '0.0 mi');

/** A hike under way, over the whole screen: the map, where the hiker is and how far they have come. */
export function LiveHike({ sessionId, state, points, time, meters, movingMs, notice, isBusy, onPause, onResume, onFinish, onDiscard }: Props) {
  const insets = useSafeAreaInsets();
  const [guide] = useState(() => readGuide(sessionId));
  const [tiles] = useState(() => (guide ? readSaved(guide.id)?.tiles : undefined));
  const [showChart, setShowChart] = useState(false);
  const [isOnChart, setIsOnChart] = useState(false);
  const here = useHere();

  // Only the points that are new are read and followed, however long the hike
  const walked = useRef({ last: 0, stored: [] as StoredPoint[], track: [] as LngLat[][], segment: -1, walk: guide && walkOf(guide.line, guide.trail), progress: START });
  const followed = useMemo(() => {
    const done = walked.current;
    const fresh = getStore().pointsSince(sessionId, done.last);
    for (const point of fresh) {
      done.last = point.t;
      done.stored.push(point);
      if (point.segment !== done.segment) done.track.push([]);
      done.segment = point.segment;
      done.track[done.track.length - 1].push([point.lon, point.lat]);
      if (!done.walk) continue;
      if (done.stored.length === 1 && startsAtEnd(guide!.line, point)) {
        done.walk = walkOf(guide!.line, guide!.trail, true);
        done.progress = { ...START, isReversed: true };
      }
      done.progress = follow(done.walk, done.progress, point);
    }
    return { track: done.track.map((stretch) => [...stretch]), walk: done.walk, progress: done.progress, climb: climbed(done.stored), newest: done.stored[done.stored.length - 1] };
  }, [sessionId, points]);

  const { walk, track } = followed;
  // Whichever is newer: the screen's own position, or the last one saved
  const isNewer = !!here && (!followed.newest || here.t > followed.newest.t);
  const position = isNewer ? here : followed.newest ?? null;
  const progress = walk && isNewer ? follow(walk, followed.progress, here) : followed.progress;
  const dot: LngLat | null = position ? [position.lon, position.lat] : null;

  const chart = useMemo(() => {
    const { elevation, elevation_profile: profile, elevation_at: at, length_m } = guide?.trail ?? {};
    return elevation && profile && length_m ? { walk: elevationWalk(guide!.trail, elevation, profile, at), elevation, profile, at } : null;
  }, [guide]);
  const part = walk && progress.along !== null ? Math.min(1, progress.along / walk.meters) : 0;
  // One way from the far end climbs what the chart has as descent
  const isBackwards = !!walk && !walk.isRoundTrip && progress.isReversed;
  let climbLeft: string | null = null;
  if (chart) {
    const { soFar } = chart.walk;
    const last = soFar.length - 1;
    const i = Math.round(part * last);
    const left = isBackwards ? soFar[last - i].down : soFar[last].up - soFar[i].up;
    climbLeft = left > 0 ? elevationFeet(left) : '0 ft';
  }

  const pace = meters > 100 && movingMs > 0 ? movingMs / 1000 / (meters / METERS_PER_MILE) : null;
  const stats = [
    { label: 'Time', value: formatElapsed(time) },
    { label: 'Walked', value: milesText(meters) },
    ...(walk
      ? [
          { label: 'To go', value: milesText(walk.meters - (progress.along ?? 0)) },
          ...(climbLeft ? [{ label: 'Climb left', value: climbLeft }] : []),
        ]
      : [
          { label: 'Climbed', value: followed.climb > 0 ? elevationFeet(followed.climb) : '0 ft' },
          { label: 'Pace /mi', value: pace ? `${Math.floor(pace / 60)}:${String(Math.floor(pace % 60)).padStart(2, '0')}` : '--' },
        ]),
  ];

  // Asked on every redraw, which comes every couple of seconds while recording
  const isOff = state === 'recording' && isOffSince(progress.strayedAt, Date.now());
  const [read, setRead] = useState<string | null>(null);
  const offText = progress.away > 300 ? formatMiles(progress.away) : `${Math.round((progress.away * 3.28084) / 10) * 10} ft`;
  const warning = !walk
    ? null
    : isOff
      ? `Off the trail: it is ${offText} away.`
      : progress.along === null && position && progress.away > 100 && Number.isFinite(progress.away)
        ? `The trail is ${offText} from here.`
        : null;

  return (
    <View style={styles.screen}>
      <View style={[styles.header, { paddingTop: insets.top + 4 }]}>
        <TouchableOpacity style={styles.back} onPress={goBack} accessibilityRole="button" accessibilityLabel="Leave this screen. Recording carries on">
          <Ionicons name="chevron-down" size={26} color={Colors.text} />
        </TouchableOpacity>
        <View style={styles.titles}>
          <Text style={styles.title} numberOfLines={1} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>
            {guide?.name ?? 'Your hike'}
          </Text>
          <Text style={[styles.state, state !== 'recording' && styles.stateStopped]} maxFontSizeMultiplier={HEADING_SCALE}>
            {state === 'recording' ? 'Recording' : state === 'paused' ? 'Paused' : 'Not recording'}
          </Text>
        </View>
        <View style={styles.back} />
      </View>

      <View style={styles.map}>
        <LiveMap line={guide?.line} track={track} here={dot} tiles={tiles} />
        <View style={styles.banners} pointerEvents="box-none">
          {warning && (
            <View style={[styles.banner, isOff && styles.bannerWarning]} accessibilityRole="alert">
              <Ionicons name="warning-outline" size={18} color={isOff ? Colors.error : Colors.text} />
              <Text style={styles.bannerText}>{warning}</Text>
            </View>
          )}
          {!position && (
            <View style={styles.banner}>
              <Text style={styles.bannerText}>Finding where you are…</Text>
            </View>
          )}
          {/* Put away once read, until it says something else */}
          {notice && notice !== read && (
            <TouchableOpacity style={styles.banner} onPress={() => setRead(notice)} accessibilityRole="button" accessibilityHint="Hides this notice">
              <Text style={styles.bannerText} accessibilityLiveRegion="polite">{notice}</Text>
              <Ionicons name="close" size={18} color={Colors.textSecondary} />
            </TouchableOpacity>
          )}
        </View>
      </View>

      <ScrollView style={styles.panel} contentContainerStyle={{ paddingBottom: insets.bottom + Spacing.gap }} scrollEnabled={!isOnChart} bounces={false}>
        <View style={styles.stats}>
          {stats.map((stat) => (
            <View key={stat.label} style={styles.stat} accessible accessibilityLabel={`${stat.label}: ${stat.value}`}>
              <Text style={styles.statValue} numberOfLines={1} adjustsFontSizeToFit maxFontSizeMultiplier={HEADING_SCALE}>{stat.value}</Text>
              <Text style={styles.statLabel} maxFontSizeMultiplier={HEADING_SCALE}>{stat.label}</Text>
            </View>
          ))}
        </View>

        {chart && (
          <>
            <TouchableOpacity style={styles.disclosure} onPress={() => setShowChart((shown) => !shown)} accessibilityRole="button" accessibilityState={{ expanded: showChart }}>
              <Text style={styles.disclosureText}>Elevation</Text>
              <Ionicons name={showChart ? 'chevron-down' : 'chevron-up'} size={18} color={Colors.textSecondary} />
            </TouchableOpacity>
            {showChart && (
              <ElevationProfile
                trail={guide!.trail}
                elevation={chart.elevation}
                profile={chart.profile}
                profileAt={chart.at}
                here={progress.along === null ? undefined : isBackwards ? 1 - part : part}
                onHold={setIsOnChart}
                onPick={() => {}}
              />
            )}
          </>
        )}

        {state === 'recording' ? (
          <Action label={isBusy ? 'Pausing…' : 'Pause'} icon="pause" onPress={onPause} disabled={isBusy} />
        ) : (
          <>
            <View style={styles.pair}>
              {/* Only once stopped, so that a tap in a pocket can't end a hike */}
              <Action label="Finish" icon="stop" quiet onPress={onFinish} disabled={isBusy} />
              <Action label={state === 'paused' ? 'Resume' : 'Continue'} icon="play" onPress={onResume} disabled={isBusy} />
            </View>
            <TouchableOpacity style={styles.discard} onPress={onDiscard} disabled={isBusy} accessibilityRole="button">
              <Text style={styles.discardText}>Discard recording</Text>
            </TouchableOpacity>
          </>
        )}
      </ScrollView>
    </View>
  );
}

function Action({ label, icon, onPress, disabled, quiet }: { label: string; icon: keyof typeof Ionicons.glyphMap; onPress: () => void; disabled: boolean; quiet?: boolean }) {
  return (
    <TouchableOpacity style={[styles.action, quiet && styles.actionQuiet, disabled && { opacity: 0.5 }]} onPress={onPress} disabled={disabled} accessibilityRole="button">
      <Ionicons name={icon} size={20} color={quiet ? Colors.text : Colors.onPrimary} />
      <Text style={[styles.actionText, quiet && styles.actionTextQuiet]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: Colors.background },
  header: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 8, paddingBottom: 8 },
  back: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  titles: { flex: 1, minWidth: 0, alignItems: 'center' },
  title: { color: Colors.text, fontSize: 18, fontWeight: '600' },
  state: { color: Colors.primary, fontSize: 13, fontWeight: '600' },
  stateStopped: { color: Colors.textSecondary },
  map: { flex: 1, minHeight: 200, backgroundColor: Colors.surface },
  banners: { position: 'absolute', top: 8, left: 8, right: 60, gap: 8 },
  banner: { flexDirection: 'row', alignItems: 'center', gap: 8, padding: 10, borderRadius: Radius.control, backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
  bannerWarning: { borderColor: Colors.error },
  bannerText: { flex: 1, color: Colors.text, fontSize: 14 },
  // The map keeps most of the screen: with the chart open this scrolls
  panel: { flexGrow: 0, maxHeight: '55%', paddingHorizontal: Spacing.screen, paddingTop: Spacing.gap },
  stats: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 8, marginBottom: Spacing.gap },
  stat: { flexGrow: 1, flexBasis: '25%', alignItems: 'center', paddingHorizontal: 2 },
  statValue: { color: Colors.text, fontSize: 24, fontWeight: '300', fontVariant: ['tabular-nums'] },
  statLabel: { color: Colors.textSecondary, fontSize: 12, marginTop: 2 },
  disclosure: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, minHeight: 44 },
  disclosureText: { ...BUTTON_TEXT, color: Colors.textSecondary },
  pair: { flexDirection: 'row', gap: Spacing.gap },
  action: { flexGrow: 1, marginTop: 8, flexDirection: 'row', gap: 8, minHeight: 56, alignItems: 'center', justifyContent: 'center', borderRadius: Radius.control, backgroundColor: Colors.primary },
  actionQuiet: { backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  actionText: { color: Colors.onPrimary, fontSize: 18, fontWeight: '600' },
  actionTextQuiet: { color: Colors.text },
  discard: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  discardText: { ...BUTTON_TEXT, color: Colors.error },
});
