import React, { useCallback, useState } from 'react';
import { Animated, Pressable, View, Text, StyleSheet, TouchableOpacity, Platform, useWindowDimensions } from 'react-native';
import { PageScroll } from '../../../components/PageScroll';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../../../constants/Colors';
import { useAuth } from '../../../context/AuthContext';
import { useBookmark } from '../../../components/BookmarkTrail';
import { DeleteRankingButton } from '../../../components/DeleteRankingButton';
import { MoreMenu } from '../../../components/MoreMenu';
import { useModerationItems } from '../../../components/Moderation';
import { ElevationProfile } from '../../../components/ElevationProfile';
import { LogHikeSheet } from '../../../components/LogHikeSheet';
import { MapCredit } from '../../../components/MapCredit';
import { Screen, WIDE_CONTENT_WIDTH } from '../../../components/Screen';
import { useIsWide, useWideHeight } from '../../../hooks/useWide';
import { PhotoCollage } from '../../../components/PhotoCollage';
import { TrailNotices } from '../../../components/TrailNotices';
import { ApiError } from '../../../lib/api';
import { timeAgo } from '../../../lib/date';
import { formatDuration, formatMile, formatMiles } from '../../../lib/format';
import { goBack } from '../../../lib/navigation';
import { hiddenScoresText } from '../../../lib/scores';
import { byRating, pageFacts, Section, toMileText, TrailSections, TrailSummary } from '../../../lib/sections';
import { BUTTON_TEXT, Radius, Spacing } from '../../../constants/Layout';
import { usePageTitle } from '../../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../../hooks/useReloadWhenBack';
import { HEADING_SCALE } from '../../../constants/Layout';
import { LoadingBar } from '../../../components/LoadingBar';
import { SavedTrailView } from '../../../components/SavedTrailView';
import { SaveOffline } from '../../../components/SaveOffline';
import { LineMap } from '../../../components/LineMap';
import { PhotoHeader } from '../../../components/PhotoHeader';
import { PostPhotos } from '../../../components/PostPhotos';
import type { Photo } from '../../../components/PhotoViewer';
import { PhotoGallery } from '../../../components/PhotoGallery';
import { mediaUrl } from '../../../lib/media';
import { SegmentedControl } from '../../../components/SegmentedControl';
import { useFadeIn } from '../../../hooks/useSoftSwitch';
import { StartHike } from '../../../components/StartHike';
import { ShareOptions } from '../../../components/ShareTrail';
import { ACTIONS_HEIGHT, TrailAction, TrailActions } from '../../../components/TrailActions';
import { readSaved } from '../../../lib/offline/saved';

/** Free photos may only be shown with their credit. */
const SOURCE_NAMES: Record<string, string> = { gpx: 'GPX file', manual: 'Logged by hand', strava: 'Strava' };
const formatRating = (rating?: number | null) => (typeof rating === 'number' ? rating.toFixed(2) : '--');

export default function RouteScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  // A negative number is a route imported onto this phone, which the server doesn't have
  if (Number(id) < 0) {
    const imported = readSaved(Number(id));
    if (imported) return <SavedTrailView saved={imported} />;
  }
  return <RouteDetailScreen />;
}

function RouteDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { api, user } = useAuth();
  const moderation = useModerationItems();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [route, setRoute] = useState<any>(null);
  const [viewMode, setViewMode] = useState<'friends' | 'global'>('friends');
  const fade = useFadeIn(viewMode);
  const [currentImageIndex, setCurrentImageIndex] = useState(0);
  // Null when the trail has none; 'error' when they couldn't be loaded
  const [sections, setSections] = useState<Section[] | 'error' | null>(null);
  // The trail's line and named places, for its map
  const [drawn, setDrawn] = useState<(Pick<TrailSections, 'line' | 'points'> & { id: string }) | null>(null);
  const [logging, setLogging] = useState<TrailSummary | null>(null);
  const [isGalleryOpen, setIsGalleryOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  usePageTitle(route?.name ?? 'Trail');
  // Where on the trail the elevation chart is being looked at, to mark on the map
  // The page holds still while a finger is on the elevation chart
  const [isOnChart, setIsOnChart] = useState(false);
  const [spot, setSpot] = useState<{ id: string; meters: number } | null>(null);
  const insets = useSafeAreaInsets();
  const column = Math.min(useWindowDimensions().width, WIDE_CONTENT_WIDTH);
  const coverHeight = useWideHeight(230, column);
  const isWide = useIsWide();
  const mapHeight = useWideHeight(300, column - Spacing.screen * 2);
  // Once the photo has scrolled away, the status bar needs a background of its own
  const [isPastPhoto, setIsPastPhoto] = useState(false);

  const bookmark = useBookmark(route?.id, !!route?.is_bookmarked);

  // Also runs on return from ranking, to show the new score; the page stays up meanwhile
  useFocusEffect(useCallback(() => {
    let isCurrent = true;
    api(`/ranking/route/${id}`)
      .then((data) => {
        if (!isCurrent) return;
        setRoute(data);
        setError(null);
        if (!data.section_count) setSections(null);
        return api<TrailSections>(`/routes/${id}/sections`)
          .then((result) => {
            if (!isCurrent) return;
            setDrawn({ id, line: result.line, points: result.points });
            setSections(data.section_count ? [...result.sections].sort(byRating) : null);
          })
          // Without sections to miss, the page only goes without its map
          .catch(() => isCurrent && data.section_count && setSections('error'));
      })
      .catch((e) => {
        if (!isCurrent) return;
        const isMissing = e instanceof ApiError && [404, 422].includes(e.status);
        setError(isMissing ? 'Trail not found.' : "Couldn't load this trail. Please try again.");
      })
      .finally(() => isCurrent && setLoading(false));
    return () => {
      isCurrent = false;
    };
  }, [id, api, attempt]));
  const isMissingSomething = (!!error && error !== 'Trail not found.') || sections === 'error';
  useReloadWhenBack(isMissingSomething, () => setAttempt((n) => n + 1));

  if (loading) {
    return (
      <Screen>
        <View style={styles.centered}>
          <LoadingBar />
        </View>
      </Screen>
    );
  }

  // Without a connection, the copy on the phone
  const saved = error && error !== 'Trail not found.' ? readSaved(Number(id)) : null;
  if (saved && !route) return <SavedTrailView saved={saved} />;

  if (error || !route) {
    return (
      <Screen>
        <View style={styles.centered}>
          <Text style={styles.errorText}>{error}</Text>
          {error !== 'Trail not found.' && (
            <TouchableOpacity
              onPress={() => {
                setLoading(true);
                setAttempt((n) => n + 1);
              }}
              style={[styles.backButton, { marginBottom: 12 }]}
              accessibilityRole="button"
            >
              <Text style={styles.backButtonText}>Try again</Text>
            </TouchableOpacity>
          )}
          <TouchableOpacity onPress={goBack} style={styles.backButton} accessibilityRole="button">
            <Text style={styles.backButtonText}>Go Back</Text>
          </TouchableOpacity>
        </View>
      </Screen>
    );
  }

  // Photos saved before credits were have only an address, so they can't be shown
  // Hikers' photos of the trail come before the free ones of what it passes
  const images: Photo[] = [
    ...(route.hiker_photos ?? []).map((photo: Photo) => ({ ...photo, url: mediaUrl(photo.url) })),
    ...(route.images ?? []).filter((photo: any) => photo.credit),
  ];
  const image = images[currentImageIndex % images.length];
  // Older ratings may have been saved with an empty comment. A review of only photos still shows
  const reviews = route.reviews[viewMode].filter((review: any) => review.text?.trim() || review.photos?.length);
  // The photo runs behind the status bar, so what sits on it starts below
  const headerHeight = (image ? coverHeight : 72) + insets.top;
  const controlTop = insets.top + (Platform.OS === 'web' ? 16 : 8);

  return (
    <Screen wide edges={['left', 'right']}>
      <PageScroll
        scrollEnabled={!isOnChart}
        showsVerticalScrollIndicator={false}
        onScroll={(event) => setIsPastPhoto(event.nativeEvent.contentOffset.y > headerHeight - 64 - insets.top)}
        scrollEventThrottle={32}
      >
        <View style={{ height: headerHeight, width: '100%' }}>
          {image && isWide && images.length > 1 && (
            // Clear of the page drawn over its foot
            <PhotoCollage photos={images} name={route.name} height={headerHeight} countAt={36} onOpen={() => setIsGalleryOpen(true)} />
          )}
          {image && !(isWide && images.length > 1) && (
            <PhotoHeader
              photos={images}
              name={route.name}
              height={headerHeight}
              index={currentImageIndex % images.length}
              onChange={setCurrentImageIndex}
              onOpen={() => setIsGalleryOpen(true)}
            />
          )}
          {image && (
            <LinearGradient
              colors={['rgba(0,0,0,0.55)', 'transparent']}
              style={[styles.scrim, { height: insets.top + 80 }]}
              pointerEvents="none"
            />
          )}

          <TouchableOpacity style={[styles.backCircle, { top: controlTop }]} onPress={goBack} accessibilityRole="button" accessibilityLabel="Go back">
            <Ionicons name="chevron-back" size={24} color={Colors.text} />
          </TouchableOpacity>
        </View>

        <View style={[styles.content, image && styles.panel, { paddingBottom: insets.bottom + ACTIONS_HEIGHT }]}>
          <View style={styles.title}>
            <Text style={styles.sectionTitle}>{route.parent ? 'section' : 'trail'}</Text>
            <Text style={styles.routeName} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{route.name}</Text>
            <Text style={styles.titleSub}>{pageFacts(route).join(' • ')}</Text>
            {route.area && <Text style={styles.area}>{route.area}</Text>}
            {route.parent && (
              <TouchableOpacity style={styles.parentLink} onPress={() => router.push(`/route/${route.parent.id}`)} accessibilityRole="link">
                <Text style={styles.parentText}>
                  part of <Text style={styles.parentName}>{route.parent.name}</Text>
                  {typeof route.start_m === 'number' && typeof route.end_m === 'number'
                    ? `, ${formatMile(route.start_m)} to ${toMileText(route.end_m)}`
                    : ''}
                </Text>
                <Ionicons name="chevron-forward" size={16} color={Colors.primary} />
              </TouchableOpacity>
            )}
          </View>
          <TrailNotices notices={route.notices ?? []} />
          {route.times_hiked > 0 && (
            <Text style={styles.timesHiked}>
              You've hiked this {route.times_hiked === 1 ? 'once' : `${route.times_hiked} times`}
              {route.last_hiked ? `, last on ${new Date(route.last_hiked).toLocaleDateString()}` : ''}.
            </Text>
          )}

          <View style={styles.ratingGrid}>
            {[
              ['Personal', route.personal_rating],
              ['Circle', route.circle_avg],
              ['Global', route.global_rating],
            ].map(([label, rating]) => (
              <View key={label} style={styles.ratingBox}>
                <Text style={styles.ratingValue}>{formatRating(rating)}</Text>
                <Text style={styles.ratingLabel}>{label}</Text>
              </View>
            ))}
          </View>

          {!route.show_scores && (
            <Text style={styles.hiddenScores}>{hiddenScoresText(route.hikes_until_scores)}</Text>
          )}

          {/* Not in a copy saved by an older version */}
          {route.my_hikes?.length > 0 && (
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Your hikes</Text>
              {route.my_hikes.map((hike: any) => {
                const { review } = hike;
                const date = hike.hiked_on ?? review?.reviewed_at;
                const day = date ? new Date(date).toLocaleDateString() : 'No date';
                // Tells two hikes of one day apart
                const facts = [
                  hike.distance_meters ? formatMiles(hike.distance_meters) : null,
                  hike.moving_time ? formatDuration(hike.moving_time) : null,
                  SOURCE_NAMES[hike.source],
                ].filter(Boolean).join(' • ');
                return (
                  <View key={hike.activity_id} style={styles.reviewCard}>
                    <TouchableOpacity
                      style={styles.hikeLink}
                      onPress={() => router.push(`/hike/${hike.activity_id}`)}
                      accessibilityRole="link"
                      accessibilityLabel={[`Your hike of ${day}`, facts].filter(Boolean).join(', ')}
                    >
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Text style={styles.reviewUser}>{day}</Text>
                        {facts ? <Text style={styles.reviewDate}>{facts}</Text> : null}
                      </View>
                      <Ionicons name="chevron-forward" size={18} color={Colors.textSecondary} />
                    </TouchableOpacity>
                    {review?.text ? <Text style={styles.reviewText}>"{review.text}"</Text> : null}
                    {hike.photos.length > 0 && (
                      <View style={styles.reviewPhotos}>
                        <PostPhotos photos={hike.photos} name={route.name} height={180} />
                      </View>
                    )}
                    <TouchableOpacity
                      style={styles.changeRating}
                      onPress={() => router.push(`/ranking?fixed_id=${route.id}&activity_id=${hike.activity_id}${review ? '&again=1' : ''}`)}
                      accessibilityRole="button"
                      accessibilityLabel={review ? 'Rerank or edit this review' : 'Review this hike'}
                    >
                      <Text style={styles.changeRatingText}>{review ? 'Rerank or edit' : 'Review this hike'}</Text>
                    </TouchableOpacity>
                  </View>
                );
              })}
              {route.is_ranked && <DeleteRankingButton trail={route} label="Delete whole ranking" onDeleted={() => setAttempt((n) => n + 1)} />}
            </View>
          )}

          {drawn?.id === id && drawn.line.length > 1 && (
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Map</Text>
              <LineMap key={id} line={drawn.line} places={drawn.points} height={mapHeight} spot={spot?.id === id ? spot.meters : null} />
            </View>
          )}

          {route.elevation && route.elevation_profile && route.length_m ? (
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Elevation</Text>
              <ElevationProfile
                key={id}
                trail={route}
                elevation={route.elevation}
                profile={route.elevation_profile}
                profileAt={route.elevation_at}
                onHold={setIsOnChart}
                onPick={(meters) => setSpot(meters === null ? null : { id, meters })}
              />
            </View>
          ) : null}

          <View style={styles.section}>
            <Text style={styles.sectionTitle} accessibilityRole="header">About this hike</Text>
            <Text style={styles.descriptionText}>
              {route.description || 'No description available yet for this trail.'}
            </Text>
          </View>

          {sections && (
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Sections</Text>
              {sections !== 'error' && <Text style={styles.sectionNote}>Lengths are one way.</Text>}
              {sections === 'error' ? (
                <Text style={styles.descriptionText}>Couldn't load the sections of this trail.</Text>
              ) : (
                sections.map((section) => (
                  <View key={section.id} style={styles.sectionRow}>
                    <TouchableOpacity
                      style={styles.sectionLink}
                      onPress={() => router.push(`/route/${section.id}`)}
                      accessibilityRole="link"
                    >
                      <Text style={styles.sectionName}>{section.name}</Text>
                      <Text style={styles.sectionFacts}>
                        {formatMiles(section.length_m)} • {section.rating === null ? '' : `${formatRating(section.rating)} • `}
                        {section.rating_count === 0 ? 'not ranked yet' : `ranked by ${section.rating_count}`}
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={styles.sectionLog}
                      onPress={() => setLogging({ ...section, parent: { id: route.id, name: route.name } })}
                      accessibilityRole="button"
                      accessibilityLabel={`I hiked ${section.name}`}
                    >
                      <Text style={styles.sectionLogText}>I hiked this</Text>
                    </TouchableOpacity>
                  </View>
                ))
              )}
            </View>
          )}

          <View style={styles.section}>
            <View style={styles.reviewHeader}>
              <Text style={[styles.sectionTitle, { marginBottom: 0 }]} accessibilityRole="header">Reviews</Text>
              <SegmentedControl
                style={styles.reviewToggle}
                options={[
                  { value: 'friends', label: 'Circle' },
                  { value: 'global', label: 'Global' },
                ]}
                value={viewMode}
                onChange={setViewMode}
              />
            </View>

            <Animated.View style={{ opacity: fade }}>
            {reviews.length > 0 ? (
              reviews.map((review: any, index: number) => {
                // A hiker has one score of the trail, so it shows once however many reviews they wrote
                const score = reviews.findIndex((each: any) => each.user_id === review.user_id) === index ? review.rating : null;
                const isOthers = review.user_id !== user?.id;
                return (
                // The three dots sit beside the card, so that using them doesn't open the hike
                <View key={index}>
                {/* A tap anywhere opens the hike. The name and the text are the links, so neither is inside the other */}
                <Pressable
                  style={styles.reviewCard}
                  onPress={() => router.push(`/hike/${review.activity_id}`)}
                  accessible={false}
                  focusable={false}
                  tabIndex={-1}
                >
                  <View style={[styles.reviewUserRow, isOthers && styles.reviewUserRowWithMenu]}>
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <TouchableOpacity style={styles.reviewUserLink} hitSlop={12} onPress={() => router.push(`/user/${review.user_id}`)} accessibilityRole="link">
                        <Text style={styles.reviewUser} numberOfLines={1}>{review.user}</Text>
                      </TouchableOpacity>
                      <View style={styles.reviewDateRow}>
                        <Text style={styles.reviewDate}>
                          {timeAgo(review.date)}{review.is_private ? ' • Friends only' : ''}
                        </Text>
                        {review.has_map && <Ionicons name="map-outline" size={12} color={Colors.textSecondary} />}
                      </View>
                    </View>
                    {typeof score === 'number' && (
                      <View style={styles.reviewRatingBadge}>
                        <Text style={styles.reviewRatingText}>{formatRating(score)}</Text>
                      </View>
                    )}
                  </View>
                  <TouchableOpacity
                    onPress={() => router.push(`/hike/${review.activity_id}`)}
                    accessibilityRole="link"
                    accessibilityLabel={[
                      `${review.user}'s hike`,
                      timeAgo(review.date),
                      review.has_map && 'Has a map',
                      typeof score === 'number' && formatRating(score),
                      review.text,
                    ].filter(Boolean).join(', ')}
                  >
                    <Text style={styles.reviewText}>{review.text ? `"${review.text}"` : 'View hike'}</Text>
                  </TouchableOpacity>
                  {review.photos?.length > 0 && (
                    <View style={styles.reviewPhotos}>
                      <PostPhotos photos={review.photos} name={route.name} height={180} />
                    </View>
                  )}
                </Pressable>
                {isOthers && (
                  <View style={styles.reviewMenu}>
                    <MoreMenu
                      title={review.user}
                      items={moderation({ userId: review.user_id, name: review.user, activityId: review.activity_id }, () => setAttempt((n) => n + 1))}
                    />
                  </View>
                )}
                </View>
                );
              })
            ) : (
              <Text style={styles.emptyText}>
                {viewMode === 'friends' ? 'No reviews from your circle yet.' : 'No reviews yet.'}
              </Text>
            )}
            </Animated.View>
          </View>
          <MapCredit />
          {image && (
            <TouchableOpacity style={styles.photoCredit} onPress={() => setIsGalleryOpen(true)} accessibilityRole="button">
              <Text style={styles.photoCreditText}>Photo credits are in the full photo view.</Text>
            </TouchableOpacity>
          )}
        </View>
      </PageScroll>
      <TrailActions>
        <SaveOffline key={route.id} trail={route} />
        <MoreMenu
          isInBar
          title="more"
          items={[
            { label: 'Share', page: <ShareOptions id={route.id} name={route.name} /> },
            { label: bookmark.isOn ? 'Remove from want to hike' : 'Want to hike', onPress: bookmark.toggle },
            ...(Platform.OS === 'web' ? [] : [{ label: 'Log a past hike', onPress: () => setLogging(route) }]),
          ]}
        />
        {Platform.OS === 'web' ? (
          <TrailAction icon="add" label="Log hike" isMain onPress={() => setLogging(route)} />
        ) : (
          <StartHike key={`start-${route.id}`} trail={route} drawn={drawn?.id === id ? drawn : null} />
        )}
      </TrailActions>
      {isPastPhoto && <View style={[styles.statusBacking, { height: insets.top }]} />}
      <PhotoGallery photos={images} isOpen={isGalleryOpen} onClose={() => setIsGalleryOpen(false)} />
      <LogHikeSheet trail={logging} onClose={() => setLogging(null)} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  centered: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: Spacing.screen,
  },
  backButton: {
    minHeight: 44,
    justifyContent: 'center',
    paddingHorizontal: 24,
    borderRadius: Radius.control,
    backgroundColor: Colors.primary,
  },
  backCircle: {
    position: 'absolute',
    left: 16,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: 'rgba(0,0,0,0.5)',
    justifyContent: 'center',
    alignItems: 'center',
  },
  panel: { marginTop: -24, borderTopLeftRadius: 24, borderTopRightRadius: 24, backgroundColor: Colors.background, paddingTop: Spacing.gap + 10 },
  title: { marginBottom: Spacing.section },
  routeName: {
    color: Colors.text,
    fontSize: 28,
    fontWeight: '300',
    letterSpacing: -0.5,
  },
  titleSub: {
    color: Colors.primary,
    fontSize: 14,
    marginTop: 4,
    fontStyle: 'italic', // Part of speech style
  },
  area: {
    color: Colors.textSecondary,
    fontSize: 14,
    marginTop: 4,
  },
  parentLink: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    minHeight: 44,
    marginBottom: -12,
  },
  parentText: {
    flexShrink: 1,
    color: Colors.textSecondary,
    fontSize: 14,
  },
  parentName: {
    color: Colors.primary,
    fontWeight: '600',
  },
  sectionNote: {
    color: Colors.textSecondary,
    fontSize: 13,
    marginTop: -8,
  },
  sectionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  sectionLink: {
    flex: 1,
    minWidth: 0,
    minHeight: 44,
    justifyContent: 'center',
  },
  sectionName: {
    color: Colors.text,
    fontSize: 16,
  },
  sectionFacts: {
    color: Colors.textSecondary,
    fontSize: 13,
    marginTop: 2,
  },
  sectionLog: {
    minHeight: 44,
    borderRadius: Radius.control,
    justifyContent: 'center',
    paddingHorizontal: 12,
    borderWidth: 1,
    borderColor: Colors.primary,
  },
  sectionLogText: { ...BUTTON_TEXT, color: Colors.primary },
  content: {
    padding: Spacing.screen,
    paddingTop: Spacing.gap,
  },
  timesHiked: { fontSize: 13, color: Colors.textSecondary, textAlign: 'center', marginBottom: Spacing.section },
  hiddenScores: {
    color: Colors.textSecondary,
    fontSize: 13,
    textAlign: 'center',
    marginTop: -16,
    marginBottom: Spacing.section,
  },
  hikeLink: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  reviewToggle: { width: 180, marginBottom: 0 },
  errorText: {
    color: Colors.text,
    fontSize: 16,
    marginBottom: 20,
  },
  backButtonText: {
    color: Colors.onPrimary,
    fontWeight: 'bold',
  },
  headerImage: {
    width: '100%',
    height: '100%',
  },
  scrim: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
  },
  statusBacking: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    backgroundColor: Colors.background,
  },
  photoCredit: { minHeight: 44, justifyContent: 'center', alignItems: 'center' },
  photoCreditText: {
    color: Colors.textSecondary,
    fontSize: 11,
  },
  changeRating: { alignSelf: 'center', marginTop: 4, minHeight: 44, justifyContent: 'center', paddingHorizontal: 12 },
  changeRatingText: { ...BUTTON_TEXT, color: Colors.primary },
  ratingGrid: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: Spacing.section,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
    paddingBottom: 24,
  },
  ratingBox: {
    alignItems: 'center',
    flex: 1,
  },
  ratingValue: {
    fontSize: 28,
    color: Colors.text,
    fontWeight: '300',
  },
  ratingLabel: {
    fontSize: 11,
    color: Colors.textSecondary,
    marginTop: 4,
    textTransform: 'uppercase',
    letterSpacing: 1,
    fontWeight: '600',
  },
  section: {
    marginBottom: Spacing.section,
  },
  sectionTitle: {
    fontSize: 16,
    color: Colors.text,
    fontWeight: '700',
    marginBottom: 12,
    textTransform: 'lowercase',
    letterSpacing: 0.5,
  },
  descriptionText: {
    fontSize: 15,
    color: Colors.textSecondary,
    lineHeight: 24,
    fontWeight: '300',
  },
  reviewHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 20,
  },
  reviewCard: {
    padding: Spacing.card,
    backgroundColor: Colors.cardBackground,
    borderRadius: Radius.card,
    marginBottom: Spacing.gap,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  reviewUserRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: 12,
    marginBottom: 8,
  },
  // Room for the three dots at the top right
  reviewUserRowWithMenu: { paddingRight: 40 },
  reviewMenu: { position: 'absolute', top: 4, right: 4 },
  // The photos keep their own space below
  reviewPhotos: { marginTop: 12, marginBottom: -16 },
  reviewUserLink: { alignSelf: 'flex-start', maxWidth: '100%' },
  reviewUser: {
    color: Colors.primary,
    fontWeight: '700',
    fontSize: 13,
  },
  reviewDate: {
    color: Colors.textSecondary,
    fontSize: 11,
    fontWeight: '300',
  },
  reviewDateRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  reviewRatingBadge: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.primary,
    borderRadius: Radius.control,
    alignSelf: 'flex-start',
  },
  reviewRatingText: {
    color: Colors.primary,
    fontSize: 12,
    fontWeight: '700',
  },
  reviewText: {
    color: Colors.text,
    fontSize: 14,
    fontStyle: 'italic',
    lineHeight: 22,
    fontWeight: '300',
  },
  emptyText: {
    color: Colors.textSecondary,
    fontStyle: 'italic',
    textAlign: 'center',
    marginTop: 20,
  },
});
