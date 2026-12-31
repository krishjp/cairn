import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Animated, StyleSheet, Text, View, ScrollView, TouchableOpacity, Modal, Linking, ActivityIndicator, TextInput, Platform, Keyboard, useWindowDimensions, RefreshControl, type NativeScrollEvent } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useAuth } from '../../context/AuthContext';
import { PlaceRow } from '../../components/PlaceRow';
import { PendingReviews } from '../../components/PendingReviews';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { ActivityCard } from '../../components/ActivityCard';
import { CairnLogo } from '../../components/CairnLogo';
import { LoadError } from '../../components/LoadError';
import { LogHikeSheet } from '../../components/LogHikeSheet';
import { MatchSheet } from '../../components/MatchSheet';
import { RecordingBanner } from '../../components/RecordingBanner';
import { SegmentedControl } from '../../components/SegmentedControl';
import { MAX_CONTENT_WIDTH, SCROLL_EDGES, Screen, WIDE_CONTENT_WIDTH } from '../../components/Screen';
import { StravaLogo } from '../../components/StravaLogo';
import { TrailFacts } from '../../components/TrailFacts';
import { useGpxUpload } from '../../hooks/useGpxUpload';
import { useIsOffline } from '../../hooks/useIsOffline';
import { useMatchActivity } from '../../hooks/useMatchActivity';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { useFadeIn } from '../../hooks/useSoftSwitch';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useTrailSearch } from '../../hooks/useTrailSearch';
import { notify } from '../../lib/dialogs';
import type { AdminNotice } from '../../lib/notices';
import { hiddenScoresText } from '../../lib/scores';
import type { TrailSummary } from '../../lib/sections';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { BUTTON_TEXT, DISMISS_KEYBOARD, Radius, Spacing } from '../../constants/Layout';
import { useFocusBorder } from '../../hooks/useFocusBorder';
import { usePageTitle } from '../../hooks/usePageTitle';
import { HEADING_SCALE } from '../../constants/Layout';
import { LoadingBar } from '../../components/LoadingBar';
import { Avatar } from '../../components/Avatar';
import { useMyPicture } from '../../hooks/useMyPicture';
import { takeFirstFeed } from '../../lib/firstFeed';
import { keptName } from '../../lib/keptAnswers';
import { readCached } from '../../lib/pageCache';

type ViewMode = 'feed' | 'mylist';

/** From this width the profile menu drops from the avatar instead of rising from the bottom. */
const WIDE_SCREEN = 768;

const FEED = '/strava/feed';
const MY_LIST = ['/ranking/personal-leaderboard', { query: { limit: 1000 } }] as const;

/** Older posts are asked for once this many screens of the feed are left below. */
const SCREENS_AHEAD = 4;
/** How long to leave it after older posts couldn't be fetched. */
const RETRY_AFTER_MS = 5000;

/** The posts of both, once each: a new post at the top moves the older ones down a place. */
const joined = (posts: any[], older: any[]) => [...posts, ...older.filter((post) => !posts.some((each) => each.id === post.id))];

/** Unranked hikes go first, since they need the user's attention. */
const unrankedFirst = (routes: any[]) => [...routes.filter((r) => !r.is_ranked), ...routes.filter((r) => r.is_ranked)];

export default function Dashboard() {
  const { user, api } = useAuth();
  const [showProfile, setShowProfile] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('feed');
  const scrollRef = useRef<ScrollView>(null);
  const fade = useFadeIn(viewMode);
  usePageTitle(viewMode === 'feed' ? 'Feed' : 'My rankings');
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const isWide = width >= WIDE_SCREEN;
  const searchFocus = useFocusBorder();
  // The hike just hidden, while it can still be brought back
  const [hiddenId, setHiddenId] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  // What the intro loaded, shown while a newer one is on its way
  const { picture: myPicture } = useMyPicture();
  const [firstFeed] = useState(() => takeFirstFeed(user?.id));
  // Else what was seen last time, until the server answers
  const [keptFeed] = useState(() => firstFeed ?? readCached<any>(keptName(FEED)!, user?.id));
  const [keptList] = useState(() => readCached<any>(keptName(...MY_LIST)!, user?.id));
  const [activities, setActivities] = useState<any[]>(keptFeed?.activities ?? []);
  const [userRankings, setUserRankings] = useState<any[]>(keptList ? unrankedFirst(keptList.routes) : []);
  const [unmatchedActivities, setUnmatchedActivities] = useState<any[]>(keptList?.unmatched_activities ?? []);
  const [showScores, setShowScores] = useState(keptFeed?.show_scores ?? false);
  const [hikesUntilScores, setHikesUntilScores] = useState(keptFeed?.hikes_until_scores ?? 0);
  const [hasOlder, setHasOlder] = useState<boolean>(keptFeed?.has_more ?? false);
  const [isLoadingOlder, setIsLoadingOlder] = useState(false);
  // Read while scrolling, where state would be a moment behind
  const older = useRef({ isLoading: false, failedAt: 0, shown: 0 });
  older.current.shown = activities.length;
  // The loading bar only shows until a view first loads; later refreshes happen in place
  const [loadedViews, setLoadedViews] = useState<Record<ViewMode, boolean>>({ feed: !!keptFeed, mylist: !!keptList });
  const [hasError, setHasError] = useState(false);
  const isOffline = useIsOffline();
  const [requestCount, setRequestCount] = useState(0);
  const [hasCountsError, setHasCountsError] = useState(false);
  // Routes named by hikers, and imported trails, that wait for an admin
  const [newRouteCount, setNewRouteCount] = useState(0);
  // Closures from parks to answer, and notices to check again
  const [noticeCount, setNoticeCount] = useState(0);
  const [reportCount, setReportCount] = useState(0);
  const [sentCount, setSentCount] = useState(0);
  const [followingCount, setFollowingCount] = useState(0);
  const [followersCount, setFollowersCount] = useState(0);
  // Places open on the map, which only the website has
  const trailSearch = useTrailSearch({ withPlaces: Platform.OS === 'web' });
  const [loggingTrail, setLoggingTrail] = useState<TrailSummary | null>(null);
  const { pickAndUpload, isUploading } = useGpxUpload();

  const [matchingActivity, setMatchingActivity] = useState<any>(null);
  const { acceptSection } = useMatchActivity();
  const { isBusy: isAccepting, run: runAccept } = useOneAtATime();

  // Settings links here with ?view=mylist when a sync leaves hikes to confirm
  const { view } = useLocalSearchParams<{ view?: ViewMode }>();
  useEffect(() => {
    if (view !== 'mylist') return;
    setViewMode('mylist');
    router.setParams({ view: undefined });
  }, [view]);

  const loadView = useCallback(
    async (mode: ViewMode) => {
      try {
        if (mode === 'feed') {
          const data = await api(FEED);
          let posts = data.activities;
          let more = !!data.has_more;
          // Those already scrolled to are fetched again too, so that the page doesn't jump
          const shown = older.current.shown;
          if (more && shown > posts.length) {
            const rest = await api(FEED, { query: { offset: posts.length, limit: Math.min(shown - posts.length, 100) } });
            posts = joined(posts, rest.activities);
            more = !!rest.has_more;
          }
          setActivities(posts);
          setHasOlder(more);
          setShowScores(data.show_scores);
          setHikesUntilScores(data.hikes_until_scores);
        } else {
          const data = await api(...MY_LIST);
          setUserRankings(unrankedFirst(data.routes));
          setUnmatchedActivities(data.unmatched_activities);
          setShowScores(data.show_scores);
          setHikesUntilScores(data.hikes_until_scores);
        }
        setHasError(false);
      } catch (err) {
        console.error(`Failed to load ${mode}:`, err);
        setHasError(true);
      } finally {
        setLoadedViews((prev) => ({ ...prev, [mode]: true }));
      }
    },
    [api]
  );

  // Fetched once even if never opened, so the rankings are there without a connection
  useEffect(() => {
    api(...MY_LIST).catch(() => {});
  }, [api]);

  const loadSocialCounts = useCallback(async () => {
    try {
      const [requests, friends] = await Promise.all([api('/users/requests'), api('/users/friends')]);
      setRequestCount(requests.length);
      setFollowingCount(friends.following?.length || 0);
      setFollowersCount(friends.followers?.length || 0);
      setSentCount(friends.sent?.length || 0);
      if (user?.isAdmin) {
        const waiting = await Promise.all(
          ['/admin/proposals', '/admin/approaches', '/admin/ends', '/admin/official'].map((path) => api(path, { query: { limit: 0 } }))
        );
        setNewRouteCount(waiting.reduce((sum, { total }) => sum + total, 0));
        const [closures, notices] = await Promise.all([
          api<{ total: number }>('/admin/closures', { query: { limit: 0 } }),
          api<AdminNotice[]>('/admin/notices'),
        ]);
        setNoticeCount(closures.total + notices.filter((notice) => notice.is_due).length);
        // On its own: a server from before reports would otherwise fail the counts above
        setReportCount(await api<{ total: number }>('/admin/reports', { query: { limit: 0 } }).then(({ total }) => total, () => 0));
      }
      setHasCountsError(false);
    } catch (err) {
      console.error('Failed to fetch social stats:', err);
      setHasCountsError(true);
    }
  }, [api, user?.isAdmin]);

  // Fetched before the end is reached, so that there is no wait there
  const loadOlder = async ({ contentOffset, contentSize, layoutMeasurement }: NativeScrollEvent) => {
    const state = older.current;
    if (viewMode !== 'feed' || !hasOlder || state.isLoading || Date.now() - state.failedAt < RETRY_AFTER_MS) return;
    if (contentSize.height - contentOffset.y - layoutMeasurement.height > SCREENS_AHEAD * layoutMeasurement.height) return;
    state.isLoading = true;
    setIsLoadingOlder(true);
    try {
      const data = await api(FEED, { query: { offset: state.shown, limit: 20 } });
      setActivities((posts) => joined(posts, data.activities));
      setHasOlder(!!data.has_more);
    } catch {
      state.failedAt = Date.now();
    } finally {
      state.isLoading = false;
      setIsLoadingOlder(false);
    }
  };

  // Re-fetch data whenever the screen comes into focus
  useFocusEffect(
    useCallback(() => {
      loadView(viewMode);
      loadSocialCounts();
    }, [viewMode, loadView, loadSocialCounts])
  );
  useReloadWhenBack(hasError, () => loadView(viewMode));
  useReloadWhenBack(hasCountsError, loadSocialCounts);

  // Offline, what was already loaded stays
  const hasContent = viewMode === 'feed' ? activities.length > 0 : userRankings.length + unmatchedActivities.length > 0;
  const isErrorShown = hasError && !(isOffline && hasContent);

  const refresh = async () => {
    setIsRefreshing(true);
    await Promise.all([loadView(viewMode), loadSocialCounts()]);
    setIsRefreshing(false);
  };

  const acceptSuggestion = (activityId: string) =>
    runAccept(async () => {
      try {
        await acceptSection(activityId);
      } catch (err: any) {
        notify("Couldn't add this section", err.message);
      }
    });

  const addGpx = async () => {
    const upload = await pickAndUpload();
    if (!upload) return;
    if (upload.already_logged) {
      setViewMode('mylist');
      notify('Already added', 'This hike is already in your list.');
      return;
    }
    if (upload.route_id) {
      router.push(`/ranking?fixed_id=${upload.route_id}&activity_id=${upload.activity.id}&logged=1`);
      return;
    }
    // No whole trail matched: it waits under "unranked", and the user can find its trail right away
    setViewMode('mylist');
    loadView('mylist');
    setMatchingActivity({ ...upload.activity, suggestion: upload.suggestion });
  };

  const ignoreActivity = async (activityId: string) => {
    try {
      await api('/strava/ignore', { method: 'POST', query: { activity_id: activityId } });
      setHiddenId(activityId);
      loadView('mylist');
    } catch (err: any) {
      notify("Couldn't hide this activity", err.message);
    }
  };

  const undoHide = async () => {
    const activityId = hiddenId;
    if (!activityId) return;
    setHiddenId(null);
    try {
      await api('/strava/restore', { method: 'POST', query: { activity_id: activityId } });
      loadView('mylist');
    } catch (err: any) {
      notify("Couldn't bring it back", err.message);
    }
  };

  useEffect(() => {
    if (!hiddenId) return;
    const timer = setTimeout(() => setHiddenId(null), 8000);
    return () => clearTimeout(timer);
  }, [hiddenId]);

  const openFromProfile = (path: '/following' | '/followers' | '/requests' | '/find_friends' | '/new_routes' | '/trail_notices' | '/reports' | '/saved_trails' | '/want_to_hike' | '/settings') => {
    setShowProfile(false);
    router.push(path);
  };

  const scrollToTop = () => {
    scrollRef.current?.scrollTo({ y: 0, animated: true });
  };

  return (
    <>
      <Screen wide edges={SCROLL_EDGES}>
        {/* Minimal Nav */}
        <View style={styles.navBar}>
          <TouchableOpacity onPress={scrollToTop} style={styles.logoTouch} accessibilityRole="button" accessibilityLabel="Scroll to top">
            <CairnLogo size={32} color={Colors.primary} />
          </TouchableOpacity>
          <View style={styles.navRight}>
            {Platform.OS === 'web' && (
              <TouchableOpacity style={styles.explore} onPress={() => router.push('/explore')} accessibilityRole="link">
                <Ionicons name="map-outline" size={16} color={Colors.primary} />
                <Text style={styles.exploreText}>Explore</Text>
              </TouchableOpacity>
            )}
            {/* The browser can't record */}
            {Platform.OS !== 'web' && (
              <TouchableOpacity style={styles.record} onPress={() => router.push('/record')} accessibilityRole="button" accessibilityLabel="Record a hike">
                <Ionicons name="footsteps" size={16} color={Colors.onPrimary} />
                <Text style={styles.recordText}>Record</Text>
              </TouchableOpacity>
            )}
            <TouchableOpacity
              onPress={() => setShowProfile(true)}
              style={styles.profileTrigger}
              accessibilityRole="button"
              accessibilityLabel={requestCount > 0 ? `Profile, ${requestCount} pending requests` : 'Profile'}
            >
              <View>
                <Avatar name={user?.name || 'U'} picture={myPicture} style={styles.avatarMini} textStyle={styles.avatarTextMini} />
                {requestCount + newRouteCount + noticeCount + reportCount > 0 && <View style={styles.notificationDot} />}
              </View>
            </TouchableOpacity>
          </View>
        </View>

        <RecordingBanner />
        <PageScroll
          ref={scrollRef}
          onScroll={({ nativeEvent }) => loadOlder(nativeEvent)}
          scrollEventThrottle={200}
          contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode={DISMISS_KEYBOARD}
          automaticallyAdjustKeyboardInsets
          refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
        >
          {/* Dashboard Title - Dictionary Style */}
          <Animated.View style={[styles.dictionaryHeader, { opacity: fade }]}>
            <View style={styles.wordRow}>
              <Text style={styles.headerWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{viewMode === 'feed' ? 'feed' : 'rankings'}</Text>
            </View>
            <Text style={styles.headerPart}>noun • <Text style={styles.subheading}>{viewMode === 'feed' ? 'Trail feed' : 'My personal list'}</Text></Text>
            {/* Both views have one, so that nothing below moves when switching */}
            <Text style={styles.headerDefinition}>
              {viewMode === 'feed'
                ? 'a real-time stream of trail activities and rankings from your mountain circle.'
                : 'every trail you have hiked, in the order you liked them, the best first.'}
            </Text>
          </Animated.View>

          <SegmentedControl
            options={[
              { value: 'feed', label: 'Mountain Circle' },
              { value: 'mylist', label: 'My Rankings' },
            ]}
            value={viewMode}
            onChange={setViewMode}
          />

          {/* Search */}
          <View style={[styles.searchInputWrapper, searchFocus.focusStyle]}>
            <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
            <TextInput
              style={[styles.searchInput, { outlineStyle: 'none' } as any]}
              placeholder={Platform.OS === 'web' ? 'search trails, parks or towns...' : 'search trails or parks...'}
              placeholderTextColor={Colors.textSecondary}
              accessibilityLabel="Search trails"
              value={trailSearch.query}
              onChangeText={trailSearch.search}
              {...searchFocus.focusProps}
              autoCapitalize="none"
              autoCorrect={false}
              selectionColor={Colors.primary}
            />
            {trailSearch.isSearching && <ActivityIndicator size="small" color={Colors.primary} />}
            {trailSearch.query ? (
              <TouchableOpacity style={styles.clearSearch} onPress={trailSearch.clear} accessibilityRole="button" accessibilityLabel="Clear search">
                <Ionicons name="close-circle" size={20} color={Colors.textSecondary} />
              </TouchableOpacity>
            ) : null}
          </View>

          {trailSearch.results.length + trailSearch.places.length > 0 && (
            <View style={styles.searchResults}>
              {trailSearch.places.map((place) => (
                <PlaceRow
                  key={`${place.kind} ${place.name} ${place.bounds}`}
                  place={place}
                  onPress={() => {
                    trailSearch.clear();
                    router.push({ pathname: '/explore', params: { place: place.name, bounds: place.bounds.join(',') } });
                  }}
                />
              ))}
              {trailSearch.results.map((result) => (
                <View key={result.id} style={styles.searchResultItem}>
                  <TouchableOpacity
                    style={styles.searchResultLink}
                    onPress={() => {
                      // Or iOS focuses the search field again on the way back
                      Keyboard.dismiss();
                      trailSearch.clear();
                      router.push(`/route/${result.id}`);
                    }}
                    accessibilityRole="link"
                  >
                    <Text style={styles.resultName}>{result.name}</Text>
                    <TrailFacts trail={result} />
                    {typeof result.rating === 'number' && <Text style={styles.resultRating}>{result.rating.toFixed(2)} rating</Text>}
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={styles.logButton}
                    onPress={() => {
                      Keyboard.dismiss();
                      trailSearch.clear();
                      setLoggingTrail(result);
                    }}
                    accessibilityRole="button"
                    accessibilityLabel={`I hiked ${result.name}`}
                  >
                    <Text style={styles.logButtonText}>I hiked this</Text>
                  </TouchableOpacity>
                </View>
              ))}
            </View>
          )}
          {trailSearch.hasNoResults && (
            <Text style={styles.noResultsText}>No trails found matching "{trailSearch.query}"</Text>
          )}

          {trailSearch.hasError && (
            <LoadError message="Couldn't search trails." onRetry={() => trailSearch.search(trailSearch.query)} />
          )}

          <TouchableOpacity
            style={styles.gpxButton}
            onPress={addGpx}
            disabled={isUploading}
            accessibilityRole="button"
            accessibilityLabel={isUploading ? 'Adding your hike' : 'Upload a GPX file'}
          >
            {isUploading ? (
              <ActivityIndicator size="small" color={Colors.primary} />
            ) : (
              <Ionicons name="cloud-upload-outline" size={18} color={Colors.primary} />
            )}
            <Text style={styles.gpxButtonText}>{isUploading ? 'Adding your hike...' : 'Upload a GPX file'}</Text>
          </TouchableOpacity>

          <View style={styles.divider} />

          <Animated.View style={{ opacity: fade }}>
          <PendingReviews />
          {!loadedViews[viewMode] ? (
            <LoadingBar style={{ marginTop: 40 }} />
          ) : isErrorShown ? (
            <View style={styles.emptyState}>
              <Text style={styles.emptyText}>{viewMode === 'feed' ? "Couldn't load the trail feed." : "Couldn't load your hikes."}</Text>
              <TouchableOpacity onPress={() => loadView(viewMode)} style={styles.retryButton} accessibilityRole="button">
                <Text style={styles.retryText}>Try again</Text>
              </TouchableOpacity>
            </View>
          ) : viewMode === 'feed' ? (
            activities.length === 0 ? (
              <View style={styles.emptyState}>
                <Text style={styles.emptyText}>No ranked hikes yet.</Text>
                <Text style={styles.emptySub}>Search for a trail you've hiked and tap "I hiked this", or follow other hikers.</Text>
                <TouchableOpacity onPress={() => router.push('/find_friends')} style={styles.retryButton} accessibilityRole="button">
                  <Text style={styles.retryText}>Find hikers</Text>
                </TouchableOpacity>
              </View>
            ) : (
              <>
                {!showScores && <ScoresHint remaining={hikesUntilScores} />}
                {activities.map((item) => <ActivityCard key={item.id} item={item} />)}
                {isLoadingOlder && <ActivityIndicator color={Colors.textSecondary} accessibilityLabel="Loading older posts" />}
              </>
            )
          ) : (
            userRankings.length === 0 && unmatchedActivities.length === 0 ? (
              <View style={styles.emptyState}>
                <Text style={styles.emptyText}>No hikes found.</Text>
                <Text style={styles.emptySub}>Search for a trail you've hiked and tap "I hiked this" to rank it.</Text>
              </View>
            ) : (
              <>
                {unmatchedActivities.length > 0 && (
                  <View style={styles.groupHeader}>
                    <Text style={styles.groupTitle} accessibilityRole="header">unranked</Text>
                    <Text style={styles.groupSub}>Find the trail for each of these hikes to rank it.</Text>
                  </View>
                )}
                {unmatchedActivities.map((item) => (
                  <ActivityCard
                    key={item.id}
                    item={item}
                    isRankView
                    isStaging
                    userName={user?.name}
                    onIgnore={() => ignoreActivity(item.id)}
                    onPromote={() => setMatchingActivity(item)}
                    onAcceptSuggestion={() => acceptSuggestion(item.id)}
                    isBusy={isAccepting}
                  />
                ))}

                {userRankings.length > 0 && unmatchedActivities.length > 0 && <View style={styles.divider} />}

                {userRankings.length > 0 && (
                  <View style={styles.groupHeader}>
                    <Text style={styles.groupTitle} accessibilityRole="header">my trails</Text>
                  </View>
                )}

                {!showScores && userRankings.some(r => r.is_ranked) && <ScoresHint remaining={hikesUntilScores} />}
                {userRankings.map((item, index) => (
                  <ActivityCard
                    key={item.id}
                    item={item}
                    // Ranked hikes follow the unranked ones, best first
                    rank={showScores && item.is_ranked ? index - userRankings.findIndex((r) => r.is_ranked) + 1 : undefined}
                    isRankView
                    showScores={showScores}
                    userName={user?.name}
                  />
                ))}
              </>
            )
          )}
          </Animated.View>
        </PageScroll>
        {hiddenId && (
          <View style={[styles.undoBar, { marginBottom: insets.bottom + Spacing.gap }]} aria-live="polite">
            <Text style={styles.undoText}>Hike hidden.</Text>
            <TouchableOpacity style={styles.undoButton} onPress={undoHide} accessibilityRole="button">
              <Text style={styles.retryText}>Undo</Text>
            </TouchableOpacity>
          </View>
        )}
      </Screen>

      <LogHikeSheet trail={loggingTrail} onClose={() => setLoggingTrail(null)} />

      <MatchSheet
        activity={matchingActivity}
        onClose={() => {
          setMatchingActivity(null);
          loadView('mylist');
        }}
      />

      {/* Profile Overlay */}
      <Modal
        visible={showProfile}
        animationType={isWide ? 'fade' : 'slide'}
        transparent={true}
        onRequestClose={() => setShowProfile(false)}
      >
        <View style={[styles.modalOverlay, isWide && styles.menuOverlay]}>
          <TouchableOpacity
            style={styles.modalDismiss}
            activeOpacity={1}
            onPress={() => setShowProfile(false)}
            // Screen readers have the menu's own close button
            accessible={false}
            focusable={false}
            aria-hidden
          />
          <View
            accessibilityViewIsModal
            style={[
              styles.modalContent,
              // A SafeAreaView inside a Modal gets no insets
              !isWide && { paddingBottom: insets.bottom + Spacing.card },
              isWide && styles.menuPopover,
              // Under the avatar, which sits at the right edge of the content column
              isWide && { top: insets.top + 60, right: Math.max((width - WIDE_CONTENT_WIDTH) / 2, 0) + Spacing.screen },
            ]}
          >
            <ScrollView showsVerticalScrollIndicator={false}>

            <View style={[styles.profileHeader, isWide && styles.profileHeaderCompact]}>
              <Avatar name={user?.name || 'U'} picture={myPicture} style={styles.avatarLarge} textStyle={styles.avatarTextLarge} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={styles.modalWordRow}>
                  <Text style={styles.profileName} numberOfLines={2} accessibilityRole="header">{user?.name || 'Explorer'}</Text>
                </View>
                <Text style={styles.profilePart}>hiker • <Text style={styles.handleSub}>@{user?.username}</Text></Text>
              </View>
              <TouchableOpacity style={styles.menuClose} onPress={() => setShowProfile(false)} accessibilityRole="button" accessibilityLabel="Close menu">
                <Ionicons name="close" size={24} color={Colors.text} />
              </TouchableOpacity>
            </View>

            <View style={[styles.statsRow, isWide && styles.profileHeaderCompact]}>
              <TouchableOpacity 
                style={styles.statItem}
                accessibilityRole="button"
                accessibilityLabel={`Following ${followingCount}`}
                onPress={() => openFromProfile('/following')}
              >
                <Text style={styles.statValue}>{followingCount}</Text>
                <Text style={styles.statLabel}>Following</Text>
              </TouchableOpacity>
              <TouchableOpacity 
                style={styles.statItem}
                accessibilityRole="button"
                accessibilityLabel={`Followers ${followersCount}`}
                onPress={() => openFromProfile('/followers')}
              >
                <Text style={styles.statValue}>{followersCount}</Text>
                <Text style={styles.statLabel}>Followers</Text>
              </TouchableOpacity>
              <TouchableOpacity 
                style={styles.statItem}
                accessibilityRole="button"
                accessibilityLabel={`Requests: ${requestCount} received, ${sentCount} sent`}
                onPress={() => openFromProfile('/requests')}
              >
                <Text style={styles.statValue}>{requestCount}</Text>
                <Text style={styles.statLabel}>Requests</Text>
                <Text style={styles.statNote}>{sentCount} sent</Text>
              </TouchableOpacity>
            </View>

            <View style={styles.menuList}>
              {user?.isAdmin && (
                <TouchableOpacity
                  style={styles.menuItem}
                  accessibilityRole="button"
                  accessibilityLabel={`New routes, ${newRouteCount} waiting`}
                  onPress={() => openFromProfile('/new_routes')}
                >
                  <Ionicons name="map-outline" size={22} color={Colors.primary} />
                  <View style={styles.menuItemContent}>
                    <Text style={styles.menuItemTitle}>new routes</Text>
                    {newRouteCount > 0 && <Text style={styles.menuItemCount}>{newRouteCount}</Text>}
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.border} />
                </TouchableOpacity>
              )}
              {user?.isAdmin && (
                <TouchableOpacity
                  style={styles.menuItem}
                  accessibilityRole="button"
                  accessibilityLabel={`Trail notices, ${noticeCount} to check`}
                  onPress={() => openFromProfile('/trail_notices')}
                >
                  <Ionicons name="alert-circle-outline" size={22} color={Colors.primary} />
                  <View style={styles.menuItemContent}>
                    <Text style={styles.menuItemTitle}>trail notices</Text>
                    {noticeCount > 0 && <Text style={styles.menuItemCount}>{noticeCount}</Text>}
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.border} />
                </TouchableOpacity>
              )}
              {user?.isAdmin && (
                <TouchableOpacity
                  style={styles.menuItem}
                  accessibilityRole="button"
                  accessibilityLabel={`Reports, ${reportCount} waiting`}
                  onPress={() => openFromProfile('/reports')}
                >
                  <Ionicons name="flag-outline" size={22} color={Colors.primary} />
                  <View style={styles.menuItemContent}>
                    <Text style={styles.menuItemTitle}>reports</Text>
                    {reportCount > 0 && <Text style={styles.menuItemCount}>{reportCount}</Text>}
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.border} />
                </TouchableOpacity>
              )}
              {user?.stravaLinked && <TouchableOpacity
                style={styles.menuItem}
                accessibilityRole="link"
                accessibilityLabel="Go to Strava"
                onPress={() => Linking.openURL('https://www.strava.com/dashboard')}
              >
                <StravaLogo size={22} />
                <View style={styles.menuItemContent}>
                  <Text style={styles.menuItemTitle}>go to strava</Text>
                </View>
                <Ionicons name="open-outline" size={18} color={Colors.border} />
              </TouchableOpacity>}

              <TouchableOpacity style={styles.menuItem} accessibilityRole="button" accessibilityLabel="Want to hike" onPress={() => openFromProfile('/want_to_hike')}>
                <Ionicons name="bookmark-outline" size={22} color={Colors.primary} />
                <View style={styles.menuItemContent}>
                  <Text style={styles.menuItemTitle}>want to hike</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={Colors.border} />
              </TouchableOpacity>
              {Platform.OS !== 'web' && (
                <TouchableOpacity style={styles.menuItem} accessibilityRole="button" accessibilityLabel="Saved trails" onPress={() => openFromProfile('/saved_trails')}>
                  <Ionicons name="download-outline" size={22} color={Colors.primary} />
                  <View style={styles.menuItemContent}>
                    <Text style={styles.menuItemTitle}>saved trails</Text>
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.border} />
                </TouchableOpacity>
              )}

              <TouchableOpacity
                style={styles.menuItem}
                accessibilityRole="button"
                accessibilityLabel="Find hikers"
                onPress={() => openFromProfile('/find_friends')}
              >
                <Ionicons name="people-outline" size={22} color={Colors.primary} />
                <View style={styles.menuItemContent}>
                  <Text style={styles.menuItemTitle}>find hikers</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={Colors.border} />
              </TouchableOpacity>

              <TouchableOpacity
                style={styles.menuItem}
                accessibilityRole="button"
                accessibilityLabel="Settings"
                onPress={() => openFromProfile('/settings')}
              >
                <Ionicons name="settings-outline" size={22} color={Colors.primary} />
                <View style={styles.menuItemContent}>
                  <Text style={styles.menuItemTitle}>settings</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={Colors.border} />
              </TouchableOpacity>

            </View>
            </ScrollView>
          </View>
        </View>
      </Modal>
    </>
  );
}

function ScoresHint({ remaining }: { remaining: number }) {
  return (
    <View style={styles.scoresHint}>
      <Ionicons name="information-circle-outline" size={16} color={Colors.primary} />
      <Text style={styles.scoresHintText}>{hiddenScoresText(remaining)}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  navBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: Spacing.screen, paddingVertical: 12 },
  logoTouch: { padding: 6 },
  navRight: { flexDirection: 'row', alignItems: 'center', gap: 15 },
  profileTrigger: { padding: 6 },
  avatarMini: { width: 32, height: 32, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, justifyContent: 'center', alignItems: 'center', position: 'relative' },
  explore: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, paddingHorizontal: 14, borderRadius: Radius.control, borderWidth: 1, borderColor: Colors.primary },
  exploreText: { ...BUTTON_TEXT, color: Colors.primary },
  record: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, paddingHorizontal: 14, borderRadius: Radius.control, backgroundColor: Colors.primary },
  recordText: { ...BUTTON_TEXT, color: Colors.onPrimary },
  avatarTextMini: { color: Colors.text, fontSize: 14, fontWeight: '700' },
  notificationDot: {
    position: 'absolute',
    top: -2,
    right: -2,
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: Colors.primary,
    borderWidth: 2,
    borderColor: Colors.background,
  },
  scrollContent: { paddingHorizontal: Spacing.screen, paddingTop: 10, paddingBottom: 40 },
  dictionaryHeader: { marginBottom: 20 },
  wordRow: { flexDirection: 'row', alignItems: 'baseline', gap: 12 },
  headerWord: { fontSize: 48, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  subheading: { color: Colors.textSecondary, fontWeight: '600' },
  headerDefinition: { fontSize: 16, color: Colors.textSecondary, marginTop: 12, lineHeight: 24, fontWeight: '300' },
  searchInputWrapper: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control, gap: 8, marginBottom: 12 },
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  clearSearch: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  searchResults: { backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, overflow: 'hidden', marginBottom: 12 },
  searchResultItem: { flexDirection: 'row', alignItems: 'center', padding: Spacing.card, borderBottomWidth: 1, borderBottomColor: Colors.border },
  searchResultLink: { flex: 1, minWidth: 0, minHeight: 44, justifyContent: 'center' },
  logButton: { minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', paddingHorizontal: 12, marginLeft: 12, borderWidth: 1, borderColor: Colors.primary },
  logButtonText: { ...BUTTON_TEXT, color: Colors.primary },
  gpxButton: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, alignSelf: 'flex-start' },
  gpxButtonText: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
  resultName: { fontSize: 16, color: Colors.text, fontWeight: '600' },
  resultRating: { fontSize: 12, color: Colors.textSecondary, marginTop: 4 },
  divider: { height: 1, backgroundColor: Colors.border, marginVertical: 12, opacity: 0.5 },
  groupHeader: { marginBottom: 12, marginTop: 8 },
  groupTitle: { fontSize: 24, fontWeight: '300', color: Colors.text, letterSpacing: -0.5 },
  groupSub: { fontSize: 12, color: Colors.textSecondary, fontStyle: 'italic', marginTop: 2 },
  noResultsText: { textAlign: 'center', color: Colors.textSecondary, marginTop: 20, fontStyle: 'italic' },
  scoresHint: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: Colors.surfaceSecondary,
    padding: 12,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: Radius.card,
    marginBottom: Spacing.gap
  },
  scoresHintText: { flex: 1, fontSize: 12, color: Colors.textSecondary, fontWeight: '400' },
  emptyState: { alignItems: 'center', marginTop: 60, paddingHorizontal: 40 },
  emptyText: { fontSize: 18, fontWeight: '300', color: Colors.text, textAlign: 'center' },
  emptySub: { fontSize: 14, color: Colors.textSecondary, textAlign: 'center', marginTop: 10, fontWeight: '300' },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'flex-end' },
  modalDismiss: { ...StyleSheet.absoluteFillObject },
  modalContent: {
    backgroundColor: Colors.background,
    borderTopLeftRadius: Radius.sheet,
    borderTopRightRadius: Radius.sheet,
    padding: Spacing.screen,
    maxHeight: '90%',
    width: '100%',
    maxWidth: MAX_CONTENT_WIDTH,
    alignSelf: 'center',
  },
  menuOverlay: { backgroundColor: 'transparent' },
  menuPopover: {
    position: 'absolute',
    width: 320,
    maxHeight: '80%',
    padding: Spacing.card,
    borderRadius: Radius.card,
    borderTopLeftRadius: Radius.card,
    borderTopRightRadius: Radius.card,
    borderWidth: 1,
    borderColor: Colors.border,
    boxShadow: '0 8px 24px rgba(0,0,0,0.6)',
  },
  profileHeaderCompact: { marginBottom: Spacing.card },
  menuClose: { width: 44, height: 44, alignSelf: 'flex-start', alignItems: 'flex-end', justifyContent: 'center' },
  profileHeader: { flexDirection: 'row', alignItems: 'center', gap: 16, marginBottom: Spacing.section },
  avatarLarge: { width: 64, height: 64, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, justifyContent: 'center', alignItems: 'center' },
  avatarTextLarge: { color: Colors.text, fontSize: 24, fontWeight: '800' },
  modalWordRow: { flexDirection: 'row', alignItems: 'baseline', gap: 8 },
  profileName: { fontSize: 24, fontWeight: '800', color: Colors.text },
  profilePart: { fontSize: 12, color: Colors.primary, fontStyle: 'italic' },
  handleSub: { color: Colors.textSecondary, fontStyle: 'normal', fontWeight: '400' },
  statsRow: { flexDirection: 'row', backgroundColor: Colors.surfaceSecondary, padding: 8, marginBottom: Spacing.section, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  statItem: { flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: Radius.control },
  statValue: { fontSize: 18, fontWeight: '800', color: Colors.text },
  statNote: { fontSize: 11, color: Colors.textSecondary, marginTop: 2 },
  statLabel: { fontSize: 12, color: Colors.textSecondary, marginTop: 4 },
  menuList: { gap: 4 },
  menuItem: { flexDirection: 'row', alignItems: 'center', minHeight: 48, paddingHorizontal: Spacing.card, backgroundColor: Colors.surfaceSecondary, borderRadius: Radius.card, gap: 16 },
  menuItemContent: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  menuItemTitle: { fontSize: 16, fontWeight: '300', color: Colors.text },
  menuItemCount: { fontSize: 13, fontWeight: '600', color: Colors.primary },
  retryButton: { padding: 16 },
  undoBar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: Spacing.gap, marginHorizontal: Spacing.screen, marginBottom: Spacing.gap, paddingLeft: Spacing.card, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  undoText: { color: Colors.text, fontSize: 14 },
  undoButton: { minHeight: 48, minWidth: 64, alignItems: 'center', justifyContent: 'center' },
  retryText: { fontSize: 16, color: Colors.primary, fontWeight: '600' },
});
