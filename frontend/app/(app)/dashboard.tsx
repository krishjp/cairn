import React, { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View, ScrollView, TouchableOpacity, Modal, Linking, ActivityIndicator, TextInput, Platform, Keyboard, useWindowDimensions, RefreshControl } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { toSessionUser, useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { ActivityCard } from '../../components/ActivityCard';
import { CairnLogo } from '../../components/CairnLogo';
import { LoadError } from '../../components/LoadError';
import { LogHikeSheet } from '../../components/LogHikeSheet';
import { MatchSheet } from '../../components/MatchSheet';
import { RecordingBanner } from '../../components/RecordingBanner';
import { MAX_CONTENT_WIDTH, SCROLL_EDGES, Screen } from '../../components/Screen';
import { StravaLogo } from '../../components/StravaLogo';
import { TrailFacts } from '../../components/TrailFacts';
import { useGpxUpload } from '../../hooks/useGpxUpload';
import { useIsOffline } from '../../hooks/useIsOffline';
import { useMatchActivity } from '../../hooks/useMatchActivity';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useTrailSearch } from '../../hooks/useTrailSearch';
import { confirm, notify } from '../../lib/dialogs';
import type { AdminNotice } from '../../lib/notices';
import { hiddenScoresText } from '../../lib/scores';
import type { TrailSummary } from '../../lib/sections';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { DISMISS_KEYBOARD, Radius, Spacing } from '../../constants/Layout';
import { useFocusBorder } from '../../hooks/useFocusBorder';
import { usePageTitle } from '../../hooks/usePageTitle';
import { AVATAR_SCALE, HEADING_SCALE } from '../../constants/Layout';
import { LoadingBar } from '../../components/LoadingBar';
import { takeFirstFeed } from '../../lib/firstFeed';

type ViewMode = 'feed' | 'mylist';

/** From this width the profile menu drops from the avatar instead of rising from the bottom. */
const WIDE_SCREEN = 768;

export default function Dashboard() {
  const { user, api, signOut, signIn } = useAuth();
  const [showProfile, setShowProfile] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('feed');
  const scrollRef = useRef<ScrollView>(null);
  usePageTitle(viewMode === 'feed' ? 'Feed' : 'My rankings');
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const isWide = width >= WIDE_SCREEN;
  const searchFocus = useFocusBorder();
  const mockFocus = useFocusBorder();
  // The hike just hidden, while it can still be brought back
  const [hiddenId, setHiddenId] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  // What the intro loaded, shown while a newer one is on its way
  const [firstFeed] = useState(() => takeFirstFeed(user?.id));
  const [activities, setActivities] = useState<any[]>(firstFeed?.activities ?? []);
  const [userRankings, setUserRankings] = useState<any[]>([]);
  const [unmatchedActivities, setUnmatchedActivities] = useState<any[]>([]);
  const [showScores, setShowScores] = useState(firstFeed?.show_scores ?? false);
  const [hikesUntilScores, setHikesUntilScores] = useState(firstFeed?.hikes_until_scores ?? 0);
  // The loading bar only shows until a view first loads; later refreshes happen in place
  const [loadedViews, setLoadedViews] = useState<Record<ViewMode, boolean>>({ feed: !!firstFeed, mylist: false });
  const [hasError, setHasError] = useState(false);
  const isOffline = useIsOffline();
  const [requestCount, setRequestCount] = useState(0);
  const [hasCountsError, setHasCountsError] = useState(false);
  // Routes named by hikers, and imported trails, that wait for an admin
  const [newRouteCount, setNewRouteCount] = useState(0);
  // Closures from parks to answer, and notices to check again
  const [noticeCount, setNoticeCount] = useState(0);
  const [mockName, setMockName] = useState('');
  const [sentCount, setSentCount] = useState(0);
  const [followingCount, setFollowingCount] = useState(0);
  const [followersCount, setFollowersCount] = useState(0);
  const trailSearch = useTrailSearch();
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
          const data = await api('/strava/feed');
          setActivities(data.activities);
          setShowScores(data.show_scores);
          setHikesUntilScores(data.hikes_until_scores);
        } else {
          const data = await api('/ranking/personal-leaderboard', { query: { limit: 1000 } });
          // Unranked hikes go first, since they need the user's attention
          setUserRankings([
            ...data.routes.filter((r: any) => !r.is_ranked),
            ...data.routes.filter((r: any) => r.is_ranked),
          ]);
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
      }
      setHasCountsError(false);
    } catch (err) {
      console.error('Failed to fetch social stats:', err);
      setHasCountsError(true);
    }
  }, [api, user?.isAdmin]);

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

  const handleMockLogin = async () => {
    if (!mockName.trim()) return;
    try {
      const data = await api('/auth/mock-login', { method: 'POST', query: { display_name: mockName.trim() } });
      setShowProfile(false);
      signIn(toSessionUser(data.user, data.token));
    } catch (err: any) {
      notify('Mock login failed', err.message);
    }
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
      router.push(`/ranking?fixed_id=${upload.route_id}`);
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

  const openFromProfile = (path: '/following' | '/followers' | '/requests' | '/find_friends' | '/new_routes' | '/trail_notices' | '/settings' | '/record') => {
    setShowProfile(false);
    router.push(path);
  };

  const handleSignOut = async () => {
    if (!(await confirm('Sign Out', 'Are you sure you want to sign out?', 'Sign Out'))) return;
    setShowProfile(false);
    signOut();
    router.replace('/');
  };

  const scrollToTop = () => {
    scrollRef.current?.scrollTo({ y: 0, animated: true });
  };

  return (
    <>
      <Screen edges={SCROLL_EDGES}>
        {/* Minimal Nav */}
        <View style={styles.navBar}>
          <TouchableOpacity onPress={scrollToTop} style={styles.logoTouch} accessibilityRole="button" accessibilityLabel="Scroll to top">
            <CairnLogo size={32} color={Colors.primary} />
          </TouchableOpacity>
          <View style={styles.navRight}>
            <TouchableOpacity
              onPress={() => setShowProfile(true)}
              style={styles.profileTrigger}
              accessibilityRole="button"
              accessibilityLabel={requestCount > 0 ? `Profile, ${requestCount} pending requests` : 'Profile'}
            >
              <View style={styles.avatarMini}>
                <Text style={styles.avatarTextMini} maxFontSizeMultiplier={AVATAR_SCALE}>{user?.name?.[0] || 'U'}</Text>
                {requestCount + newRouteCount + noticeCount > 0 && <View style={styles.notificationDot} />}
              </View>
            </TouchableOpacity>
          </View>
        </View>

        <RecordingBanner />
        <ScrollView
          ref={scrollRef}
          contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode={DISMISS_KEYBOARD}
          automaticallyAdjustKeyboardInsets
          refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
        >
          {/* Dashboard Title - Dictionary Style */}
          <View style={styles.dictionaryHeader}>
            <View style={styles.wordRow}>
              <Text style={styles.headerWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{viewMode === 'feed' ? 'feed' : 'rankings'}</Text>
            </View>
            <Text style={styles.headerPart}>noun • <Text style={styles.subheading}>{viewMode === 'feed' ? 'Trail feed' : 'My personal list'}</Text></Text>
            {viewMode === 'feed' && (
              <Text style={styles.headerDefinition}>
                a real-time stream of trail activities and rankings from your mountain circle.
              </Text>
            )}
          </View>

          {/* View Switcher */}
          <View style={styles.viewSwitcher} accessibilityRole="tablist">
            <TouchableOpacity
              style={[styles.switchTab, viewMode === 'feed' && styles.switchTabActive]}
              onPress={() => setViewMode('feed')}
              accessibilityRole="tab"
              aria-selected={viewMode === 'feed'}
            >
              <Text style={[styles.switchText, viewMode === 'feed' && styles.switchTextActive]}>Mountain Circle</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={[styles.switchTab, viewMode === 'mylist' && styles.switchTabActive]}
              onPress={() => setViewMode('mylist')}
              accessibilityRole="tab"
              aria-selected={viewMode === 'mylist'}
            >
              <Text style={[styles.switchText, viewMode === 'mylist' && styles.switchTextActive]}>My Rankings</Text>
            </TouchableOpacity>
          </View>

          {/* Search */}
          <View style={[styles.searchInputWrapper, searchFocus.focusStyle]}>
            <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
            <TextInput
              style={[styles.searchInput, { outlineStyle: 'none' } as any]}
              placeholder="search trails..."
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

          {trailSearch.results.length > 0 && (
            <View style={styles.searchResults}>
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

          {/* Content View */}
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
        </ScrollView>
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
              isWide && { top: insets.top + 60, right: Math.max((width - MAX_CONTENT_WIDTH) / 2, 0) + Spacing.screen },
            ]}
          >
            <ScrollView showsVerticalScrollIndicator={false}>

            <View style={[styles.profileHeader, isWide && styles.profileHeaderCompact]}>
              <View style={styles.avatarLarge}>
                <Text style={styles.avatarTextLarge} maxFontSizeMultiplier={AVATAR_SCALE}>{user?.name?.[0] || 'U'}</Text>
              </View>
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
                    <Text style={styles.menuItemSub}>{newRouteCount === 0 ? 'None waiting' : `${newRouteCount} waiting for approval`}</Text>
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
                    <Text style={styles.menuItemSub}>{noticeCount === 0 ? 'None to check' : `${noticeCount} to check`}</Text>
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.border} />
                </TouchableOpacity>
              )}
              {user?.isAdmin && (
                <View style={styles.devPortal}>
                  <Text style={styles.devTitle}>developer portal</Text>
                  <View style={styles.mockInputRow}>
                    <TextInput
                      style={[styles.mockInput, { outlineStyle: 'none' } as any, mockFocus.focusStyle]}
                      {...mockFocus.focusProps}
                      placeholder="Mock Hiker Name..."
                      value={mockName}
                      onChangeText={setMockName}
                      placeholderTextColor={Colors.textSecondary}
                    />
                    <TouchableOpacity style={styles.mockButton} onPress={handleMockLogin} accessibilityRole="button" accessibilityLabel="Switch hiker">
                      <Ionicons name="swap-horizontal" size={18} color={Colors.onPrimary} />
                    </TouchableOpacity>
                  </View>
                </View>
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
                  <Text style={styles.menuItemSub}>Open your dashboard</Text>
                </View>
                <Ionicons name="open-outline" size={18} color={Colors.border} />
              </TouchableOpacity>}

              {Platform.OS !== 'web' && (
                <TouchableOpacity
                  style={styles.menuItem}
                  accessibilityRole="button"
                  accessibilityLabel="Record a hike"
                  onPress={() => openFromProfile('/record')}
                >
                  <Ionicons name="footsteps-outline" size={22} color={Colors.primary} />
                  <View style={styles.menuItemContent}>
                    <Text style={styles.menuItemTitle}>record a hike</Text>
                    <Text style={styles.menuItemSub}>Low-battery test recorder</Text>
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
                  <Text style={styles.menuItemSub}>Grow your community</Text>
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
                  <Text style={styles.menuItemSub}>Connections & Preferences</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={Colors.border} />
              </TouchableOpacity>

              <TouchableOpacity style={[styles.menuItem, { marginTop: 12 }]} onPress={handleSignOut} accessibilityRole="button" accessibilityLabel="Sign out">
                <Ionicons name="log-out-outline" size={22} color={Colors.error} />
                <View style={styles.menuItemContent}>
                  <Text style={[styles.menuItemTitle, { color: Colors.error }]}>sign out</Text>
                </View>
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
  viewSwitcher: { flexDirection: 'row', marginBottom: 24, backgroundColor: Colors.surfaceSecondary, padding: 3, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  switchTab: { flex: 1, minHeight: 44, justifyContent: 'center', alignItems: 'center', borderRadius: Radius.control },
  switchTabActive: { backgroundColor: Colors.background, elevation: 2 },
  switchText: { fontSize: 14, color: Colors.textSecondary, fontWeight: '500' },
  switchTextActive: { color: Colors.text, fontWeight: '700' },
  searchInputWrapper: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control, gap: 8, marginBottom: 12 },
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  clearSearch: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  searchResults: { backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, overflow: 'hidden', marginBottom: 12 },
  searchResultItem: { flexDirection: 'row', alignItems: 'center', padding: Spacing.card, borderBottomWidth: 1, borderBottomColor: Colors.border },
  searchResultLink: { flex: 1, minWidth: 0, minHeight: 44, justifyContent: 'center' },
  logButton: { minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', paddingHorizontal: 12, marginLeft: 12, borderWidth: 1, borderColor: Colors.primary },
  logButtonText: { color: Colors.primary, fontSize: 11, fontWeight: '800', textTransform: 'uppercase' },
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
  menuItem: { flexDirection: 'row', alignItems: 'center', padding: Spacing.card, backgroundColor: Colors.surfaceSecondary, borderRadius: Radius.card, gap: 16 },
  menuItemContent: { flex: 1 },
  menuItemTitle: { fontSize: 16, fontWeight: '300', color: Colors.text },
  menuItemSub: { fontSize: 12, color: Colors.textSecondary, marginTop: 2 },
  devPortal: {
    padding: Spacing.card,
    borderRadius: Radius.card,
    backgroundColor: 'rgba(67, 160, 71, 0.05)',
    borderWidth: 1,
    borderColor: 'rgba(67, 160, 71, 0.2)',
    marginBottom: 16,
  },
  devTitle: {
    fontSize: 10,
    fontWeight: '700',
    color: Colors.primary,
    textTransform: 'uppercase',
    letterSpacing: 1.5,
    marginBottom: 10,
  },
  mockInputRow: {
    flexDirection: 'row',
    gap: 8,
  },
  mockInput: {
    flex: 1,
    minWidth: 0,
    height: 44,
    borderRadius: Radius.control,
    backgroundColor: Colors.background,
    borderWidth: 1,
    borderColor: Colors.border,
    paddingHorizontal: 12,
    color: Colors.text,
    fontSize: 16,
  },
  mockButton: {
    backgroundColor: Colors.primary,
    width: 44,
    height: 44,
    borderRadius: Radius.control,
    justifyContent: 'center',
    alignItems: 'center',
  },
  retryButton: { padding: 16 },
  undoBar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: Spacing.gap, marginHorizontal: Spacing.screen, marginBottom: Spacing.gap, paddingLeft: Spacing.card, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  undoText: { color: Colors.text, fontSize: 14 },
  undoButton: { minHeight: 48, minWidth: 64, alignItems: 'center', justifyContent: 'center' },
  retryText: { fontSize: 16, color: Colors.primary, fontWeight: '600' },
});
