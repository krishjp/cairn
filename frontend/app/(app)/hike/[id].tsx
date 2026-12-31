import React, { useCallback, useMemo, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View, useWindowDimensions } from 'react-native';
import { PageScroll } from '../../../components/PageScroll';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { EditHikeSheet } from '../../../components/EditHikeSheet';
import { HikeActions } from '../../../components/HikeActions';
import { LineMap } from '../../../components/LineMap';
import { OffTrailNote } from '../../../components/OffTrailNote';
import { ReviewPhotos } from '../../../components/ReviewPhotos';
import { ACTIONS_HEIGHT } from '../../../components/TrailActions';
import { type Photo, PhotoViewer } from '../../../components/PhotoViewer';
import { mediaUrl } from '../../../lib/media';
import { timeAgo, toDay } from '../../../lib/date';
import { useArrived } from '../../../lib/photoQueue';
import { LoadError } from '../../../components/LoadError';
import { SCROLL_EDGES, Screen, WIDE_CONTENT_WIDTH } from '../../../components/Screen';
import { useWideHeight } from '../../../hooks/useWide';
import { Colors } from '../../../constants/Colors';
import { HEADING_SCALE, Spacing } from '../../../constants/Layout';
import { useAuth } from '../../../context/AuthContext';
import { usePageTitle } from '../../../hooks/usePageTitle';
import { useRemovePhoto } from '../../../hooks/useRemovePhoto';
import { useReloadWhenBack } from '../../../hooks/useReloadWhenBack';
import { ApiError } from '../../../lib/api';
import { formatDuration, formatMiles } from '../../../lib/format';
import { goBack } from '../../../lib/navigation';
import type { OffTrail } from '../../../lib/sections';
import type { LinePoint } from '../../../lib/trailMap';
import { LoadingBar } from '../../../components/LoadingBar';

interface Hike {
  trail: { id: number; name: string };
  hiker: string | null;
  hiker_id: string;
  is_mine: boolean;
  is_ranked: boolean;
  /** Only friends can see it. */
  is_private: boolean;
  /** Whether this hike has a review of its own. */
  is_reviewed: boolean;
  /** The one score of the trail, from all their reviews. */
  trail_rating: number | null;
  review: string | null;
  reviewed_at: string | null;
  photos?: Photo[];
  // Hikes from Strava show these only to the hiker
  start_date: string | null;
  distance: number | null;
  moving_time: number | null;
  /** Start to finish, rests included. */
  elapsed_time: number | null;
  /** Set for the hiker until they say what to do about it. */
  off_trail?: OffTrail | null;
  /** The part on the trail. Empty when nothing was recorded. */
  line: LinePoint[];
}

const formatDate = (date: string) => new Date(date).toLocaleDateString();

export default function HikeScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  // A link can swap one hike for another in place, and the map only finds its area once
  return <HikePage key={id} id={id} />;
}

/** One person's hike: where they went, how long it took and what they thought of it. */
function HikePage({ id }: { id: string }) {
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  const mapHeight = useWideHeight(340, Math.min(useWindowDimensions().width, WIDE_CONTENT_WIDTH) - Spacing.screen * 2);
  const [hike, setHike] = useState<Hike | null>(null);
  const [error, setError] = useState<'missing' | 'failed' | null>(null);
  const [attempt, setAttempt] = useState(0);
  const arrived = useArrived();
  const [viewing, setViewing] = useState<number | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const located = useMemo(() => (hike?.photos ?? []).filter((photo) => photo.at).map((photo) => ({ ...photo, url: mediaUrl(photo.url) })), [hike]);
  const removePhoto = useRemovePhoto(() => {
    setViewing(null);
    setAttempt((n) => n + 1);
  });
  const pins = useMemo(() => located.map((photo) => photo.at!), [located]);
  usePageTitle(hike ? `${hike.hiker ?? 'Explorer'} on ${hike.trail.name}` : 'Hike');

  // Also runs on return from ranking, to show the new score; the page stays up meanwhile
  useFocusEffect(
    useCallback(() => {
      let isCurrent = true;
      api<Hike>(`/activities/${id}`)
        .then((found) => {
          if (!isCurrent) return;
          setHike(found);
          setError(null);
        })
        .catch((e) => isCurrent && setError(e instanceof ApiError && [404, 422].includes(e.status) ? 'missing' : 'failed'));
      return () => {
        isCurrent = false;
      };
    }, [api, id, attempt, arrived])
  );
  useReloadWhenBack(error === 'failed' && !hike, () => setAttempt((n) => n + 1));

  // Without a trail it has no page, and waits in My Rankings
  const leaveOrReload = (routeId?: number | null) =>
    routeId === null ? router.dismissTo('/dashboard?view=mylist') : setAttempt((n) => n + 1);
  const openTrail = () => hike && router.push(`/route/${hike.trail.id}`);
  const facts = hike
    ? [
        { label: 'Distance', value: hike.distance && formatMiles(hike.distance) },
        { label: 'Time', value: (hike.elapsed_time ?? hike.moving_time) && formatDuration(hike.elapsed_time ?? hike.moving_time) },
        // Said only when rests make the two differ
        { label: 'Moving', value: hike.elapsed_time && hike.moving_time && hike.elapsed_time - hike.moving_time >= 60 ? formatDuration(hike.moving_time) : null },
        { label: hike.is_mine ? 'Your trail score' : 'Their trail score', value: hike.trail_rating?.toFixed(2) },
      ].filter((fact) => fact.value)
    : [];

  return (
    <Screen wide edges={SCROLL_EDGES}>
      <TouchableOpacity style={styles.back} onPress={goBack} accessibilityRole="button" accessibilityLabel="Go back">
        <Ionicons name="chevron-back" size={24} color={Colors.text} />
      </TouchableOpacity>
      {error === 'missing' ? (
        <Text style={styles.missing}>This hike isn't here, or isn't shared with you.</Text>
      ) : error && !hike ? (
        <LoadError message="Couldn't load this hike." onRetry={() => setAttempt((n) => n + 1)} />
      ) : !hike ? (
        <LoadingBar style={styles.loading} />
      ) : (
        <PageScroll contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + ACTIONS_HEIGHT }]} showsVerticalScrollIndicator={false}>
          <TouchableOpacity
            style={styles.hikerLink}
            hitSlop={12}
            onPress={() => router.push(`/user/${hike.hiker_id}`)}
            disabled={hike.is_mine}
            accessibilityRole={hike.is_mine ? undefined : 'link'}
          >
            <Text style={styles.hiker}>{hike.is_mine ? 'Your hike' : hike.hiker ?? 'Explorer'}</Text>
          </TouchableOpacity>
          <TouchableOpacity onPress={openTrail} accessibilityRole="link">
            <Text style={[styles.trail, hike.trail.name.length > 24 && styles.trailLong]} maxFontSizeMultiplier={HEADING_SCALE}>
              {hike.trail.name}
            </Text>
          </TouchableOpacity>
          {hike.start_date && <Text style={styles.date}>hiked on {formatDate(hike.start_date)}</Text>}

          {hike.is_private && (
            <View style={styles.audience}>
              <Ionicons name="people" size={16} color={Colors.textSecondary} />
              <Text style={styles.audienceText}>Friends only</Text>
            </View>
          )}

          {hike.off_trail && (
            <View style={styles.section}>
              <OffTrailNote hike={hike.off_trail} onSettled={leaveOrReload} />
            </View>
          )}

          {facts.length > 0 && (
            <View style={styles.facts}>
              {facts.map(({ label, value }) => (
                <View key={label} style={styles.fact}>
                  <Text style={styles.factValue}>{value}</Text>
                  <Text style={styles.factLabel}>{label}</Text>
                </View>
              ))}
            </View>
          )}

          {hike.line.length > 1 && (
            <View style={styles.section}>
              <LineMap line={hike.line} height={mapHeight} smooth pins={pins} onPin={setViewing} />
              {located.length > 0 && <Text style={[styles.note, { marginTop: -8 }]}>Tap a dot to see the photo taken there.</Text>}
              <Text style={[styles.note, { marginTop: located.length ? 0 : -8 }]}>Only the part on this trail is shown.</Text>
            </View>
          )}

          {hike.review && (
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Review</Text>
              <Text style={styles.review}>"{hike.review}"</Text>
              {hike.reviewed_at && <Text style={styles.note}>{timeAgo(hike.reviewed_at)}</Text>}
            </View>
          )}

          <ReviewPhotos
            activityId={id}
            name={hike.trail.name}
            photos={hike.photos ?? []}
            canAdd={hike.is_mine && hike.is_reviewed}
            onChanged={() => setAttempt((n) => n + 1)}
          />

        </PageScroll>
      )}
      {hike && error !== 'missing' && (
        <HikeActions
          activityId={id}
          hike={hike}
          onEditHike={() => setIsEditing(true)}
          onChanged={() => setAttempt((n) => n + 1)}
        />
      )}
      {isEditing && hike && (
        <EditHikeSheet
          id={id}
          day={hike.start_date ? toDay(new Date(hike.start_date)) : ''}
          seconds={hike.elapsed_time ?? hike.moving_time}
          onClose={() => setIsEditing(false)}
          onSaved={() => {
            setIsEditing(false);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      <PhotoViewer photos={located} index={viewing} onChange={(index) => setViewing((open) => (open === null ? null : index))} onClose={() => setViewing(null)}
        onRemove={hike?.is_mine ? removePhoto : undefined}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  back: { width: 44, height: 44, marginLeft: Spacing.screen - 12, marginTop: 8, alignItems: 'center', justifyContent: 'center' },
  loading: { marginTop: 80 },
  missing: { color: Colors.textSecondary, fontSize: 16, fontStyle: 'italic', textAlign: 'center', marginTop: 80, marginHorizontal: Spacing.screen },
  content: { paddingHorizontal: Spacing.screen, paddingTop: 8 },
  hikerLink: { alignSelf: 'flex-start' },
  hiker: { color: Colors.primary, fontSize: 16, fontWeight: '600', marginBottom: 4 },
  trail: { color: Colors.text, fontSize: 40, fontWeight: '300', letterSpacing: -1 },
  trailLong: { fontSize: 28, letterSpacing: -0.5 },
  date: { color: Colors.textSecondary, fontSize: 14, fontStyle: 'italic', marginTop: 4 },
  audience: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 8 },
  audienceText: { color: Colors.textSecondary, fontSize: 14 },
  facts: { flexDirection: 'row', flexWrap: 'wrap', gap: 12, marginTop: 24, paddingVertical: 16, borderTopWidth: 1, borderBottomWidth: 1, borderColor: Colors.border },
  fact: { flexGrow: 1, flexBasis: 88, alignItems: 'center' },
  factValue: { color: Colors.text, fontSize: 24, fontWeight: '300' },
  factLabel: { color: Colors.textSecondary, fontSize: 12, marginTop: 4 },
  section: { marginTop: 24 },
  sectionTitle: { color: Colors.text, fontSize: 18, fontWeight: '600', marginBottom: 8 },
  review: { color: Colors.text, fontSize: 18, lineHeight: 28, fontStyle: 'italic', fontWeight: '300' },
  note: { color: Colors.textSecondary, fontSize: 13, marginTop: 8 },
});
