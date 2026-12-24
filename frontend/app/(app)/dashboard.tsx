import React, { useCallback, useRef, useState } from 'react';
import { StyleSheet, Text, View, ScrollView, TouchableOpacity, Modal, Linking, ActivityIndicator, TextInput, Platform } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { toSessionUser, useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { ActivityCard } from '../../components/ActivityCard';
import { CairnLogo } from '../../components/CairnLogo';
import { LogHikeSheet } from '../../components/LogHikeSheet';
import { MAX_CONTENT_WIDTH, Screen } from '../../components/Screen';
import { StravaLogo } from '../../components/StravaLogo';
import { useGpxUpload } from '../../hooks/useGpxUpload';
import { useTrailSearch } from '../../hooks/useTrailSearch';
import { notify } from '../../lib/dialogs';
import { router, useFocusEffect } from 'expo-router';

type ViewMode = 'feed' | 'mylist';

export default function Dashboard() {
  const { user, api, signOut, signIn } = useAuth();
  const [showProfile, setShowProfile] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('feed');
  const scrollRef = useRef<ScrollView>(null);
  const [activities, setActivities] = useState<any[]>([]);
  const [userRankings, setUserRankings] = useState<any[]>([]);
  const [unmatchedActivities, setUnmatchedActivities] = useState<any[]>([]);
  const [showScores, setShowScores] = useState(false);
  // The spinner only shows until a view first loads; later refreshes happen in place
  const [loadedViews, setLoadedViews] = useState<Record<ViewMode, boolean>>({ feed: false, mylist: false });
  const [hasError, setHasError] = useState(false);
  const [requestCount, setRequestCount] = useState(0);
  const [mockName, setMockName] = useState('');
  const [sentCount, setSentCount] = useState(0);
  const [followingCount, setFollowingCount] = useState(0);
  const [followersCount, setFollowersCount] = useState(0);
  const trailSearch = useTrailSearch();
  const [loggingTrail, setLoggingTrail] = useState<any>(null);
  const { pickAndUpload, isUploading } = useGpxUpload();

  // Matching Modal State
  const [matchingActivity, setMatchingActivity] = useState<any>(null);
  const [isPromoting, setIsPromoting] = useState(false);
  const matchSearch = useTrailSearch();

  const loadView = useCallback(
    async (mode: ViewMode) => {
      try {
        if (mode === 'feed') {
          const data = await api('/strava/feed');
          setActivities(data.activities);
          setShowScores(data.show_scores);
        } else {
          const data = await api('/ranking/personal-leaderboard', { query: { limit: 1000 } });
          // Unranked hikes go first, since they need the user's attention
          setUserRankings([
            ...data.routes.filter((r: any) => !r.is_ranked),
            ...data.routes.filter((r: any) => r.is_ranked),
          ]);
          setUnmatchedActivities(data.unmatched_activities);
          setShowScores(data.show_scores);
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
    } catch (err) {
      console.error('Failed to fetch social stats:', err);
    }
  }, [api]);

  // Re-fetch data whenever the screen comes into focus
  useFocusEffect(
    useCallback(() => {
      loadView(viewMode);
      loadSocialCounts();
    }, [viewMode, loadView, loadSocialCounts])
  );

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

  const closeMatchModal = () => {
    setMatchingActivity(null);
    matchSearch.clear();
  };

  const promoteActivity = async (routeId: number) => {
    if (!matchingActivity || isPromoting) return;
    setIsPromoting(true);
    try {
      await api('/strava/promote', {
        method: 'POST',
        query: { activity_id: matchingActivity.id, route_id: routeId },
      });
      closeMatchModal();
      loadView('mylist');
    } catch (err: any) {
      notify("Couldn't match this activity", err.message);
    } finally {
      setIsPromoting(false);
    }
  };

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
    // No trail matched: it waits in the staging area, and the user can pick the trail right away
    setViewMode('mylist');
    loadView('mylist');
    setMatchingActivity(upload.activity);
  };

  const ignoreActivity = async (activityId: string) => {
    try {
      await api('/strava/ignore', { method: 'POST', query: { activity_id: activityId } });
      loadView('mylist');
    } catch (err: any) {
      notify("Couldn't hide this activity", err.message);
    }
  };

  const openFromProfile = (path: '/following' | '/followers' | '/requests' | '/find_friends' | '/settings' | '/record') => {
    setShowProfile(false);
    router.push(path);
  };

  const scrollToTop = () => {
    scrollRef.current?.scrollTo({ y: 0, animated: true });
  };

  return (
    <>
      <Screen>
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
                <Text style={styles.avatarTextMini}>{user?.name?.[0] || 'U'}</Text>
                {requestCount > 0 && <View style={styles.notificationDot} />}
              </View>
            </TouchableOpacity>
          </View>
        </View>

        <ScrollView
          ref={scrollRef}
          contentContainerStyle={styles.scrollContent}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
        >
          {/* Dashboard Title - Dictionary Style */}
          <View style={styles.dictionaryHeader}>
            <View style={styles.wordRow}>
              <Text style={styles.headerWord}>{viewMode === 'feed' ? 'feed' : 'rankings'}</Text>
            </View>
            <Text style={styles.headerPart}>noun • <Text style={styles.subheading}>{viewMode === 'feed' ? 'Trail feed' : 'My personal list'}</Text></Text>
            {viewMode === 'feed' && (
              <Text style={styles.headerDefinition}>
                a real-time stream of trail activities and rankings from your mountain circle.
              </Text>
            )}
          </View>

          {/* View Switcher */}
          <View style={styles.viewSwitcher}>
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
          <View style={styles.searchInputWrapper}>
            <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
            <TextInput
              style={[styles.searchInput, { outlineStyle: 'none' } as any]}
              placeholder="search trails..."
              placeholderTextColor={Colors.textSecondary}
              accessibilityLabel="Search trails"
              value={trailSearch.query}
              onChangeText={trailSearch.search}
              autoCapitalize="none"
              autoCorrect={false}
              selectionColor={Colors.primary}
            />
            {trailSearch.isSearching && <ActivityIndicator size="small" color={Colors.primary} />}
          </View>

          {trailSearch.results.length > 0 && (
            <View style={styles.searchResults}>
              {trailSearch.results.map((result) => (
                <View key={result.id} style={styles.searchResultItem}>
                  <TouchableOpacity
                    style={styles.searchResultLink}
                    onPress={() => {
                      trailSearch.clear();
                      router.push(`/route/${result.id}`);
                    }}
                    accessibilityRole="link"
                  >
                    <Text style={styles.resultName}>{result.name}</Text>
                    {showScores && <Text style={styles.resultRating}>{(result.rating || 0).toFixed(2)} rating</Text>}
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={styles.logButton}
                    onPress={() => {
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

          <TouchableOpacity style={styles.gpxButton} onPress={addGpx} disabled={isUploading} accessibilityRole="button">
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
            <ActivityIndicator size="large" color={Colors.primary} style={{ marginTop: 40 }} />
          ) : hasError ? (
            <View style={styles.emptyState}>
              <Text style={styles.emptyText}>Couldn't load your hikes.</Text>
              <TouchableOpacity onPress={() => loadView(viewMode)} style={styles.retryButton} accessibilityRole="button">
                <Text style={styles.retryText}>Try again</Text>
              </TouchableOpacity>
            </View>
          ) : viewMode === 'feed' ? (
            activities.length === 0 ? (
              <View style={styles.emptyState}>
                <Text style={styles.emptyText}>No ranked hikes yet.</Text>
                <Text style={styles.emptySub}>Search for a trail you've hiked and tap "I hiked this", or follow other hikers.</Text>
              </View>
            ) : (
              activities.map((item) => <ActivityCard key={item.id} item={item} />)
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
                  <View style={styles.stagingAreaHeader}>
                    <Text style={styles.stagingAreaTitle}>staging area</Text>
                    <Text style={styles.stagingAreaSub}>Promote these activities to trails to start ranking.</Text>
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
                  />
                ))}

                {(userRankings.length > 0 || unmatchedActivities.length > 0) && <View style={styles.divider} />}

                {userRankings.length > 0 && (
                  <View style={styles.stagingAreaHeader}>
                    <Text style={styles.stagingAreaTitle}>my trails</Text>
                  </View>
                )}

                {!showScores && userRankings.some(r => r.is_ranked) && (
                  <View style={styles.calibrationInfo}>
                    <Ionicons name="information-circle-outline" size={16} color={Colors.primary} />
                    <Text style={styles.calibrationInfoText}>
                      Scoring is hidden until you rank at least 5 hikes.
                    </Text>
                  </View>
                )}
                {userRankings.map((item) => (
                  <ActivityCard key={item.id} item={item} isRankView showScores={showScores} userName={user?.name} />
                ))}
              </>
            )
          )}
        </ScrollView>
      </Screen>

      <LogHikeSheet trail={loggingTrail} onClose={() => setLoggingTrail(null)} />

      {/* Match Trail Modal */}
      <Modal
        visible={matchingActivity !== null}
        animationType="fade"
        transparent={true}
        onRequestClose={closeMatchModal}
      >
        <View style={styles.matchModalOverlay}>
          <View style={styles.matchModalContent}>
            <View style={styles.matchModalHeader}>
              <Text style={styles.matchModalTitle}>promote to trail</Text>
              <TouchableOpacity onPress={closeMatchModal} style={styles.modalClose} accessibilityRole="button" accessibilityLabel="Close">
                <Ionicons name="close" size={24} color={Colors.text} />
              </TouchableOpacity>
            </View>

            <Text style={styles.matchModalSub}>This track isn't on a trail we know. Search for the one you hiked:</Text>

            <View style={styles.matchSearchInputWrapper}>
              <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
              <TextInput
                style={[styles.matchSearchInput, { outlineStyle: 'none' } as any]}
                placeholder="search trail database..."
                placeholderTextColor={Colors.textSecondary}
                value={matchSearch.query}
                onChangeText={matchSearch.search}
                autoFocus={true}
                selectionColor={Colors.primary}
              />
              {matchSearch.isSearching && <ActivityIndicator size="small" color={Colors.primary} />}
            </View>

            <ScrollView style={styles.matchSearchResultsList} keyboardShouldPersistTaps="handled">
              {matchSearch.results.map((result) => (
                <TouchableOpacity
                  key={result.id}
                  style={styles.matchResultItem}
                  onPress={() => promoteActivity(result.id)}
                  disabled={isPromoting}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.matchResultName}>{result.name}</Text>
                  </View>
                  <Ionicons name="chevron-forward" size={18} color={Colors.primary} />
                </TouchableOpacity>
              ))}
              {matchSearch.hasNoResults && (
                <Text style={styles.noResultsText}>No trails found matching "{matchSearch.query}"</Text>
              )}
            </ScrollView>
          </View>
        </View>
      </Modal>

      {/* Profile Overlay */}
      <Modal
        visible={showProfile}
        animationType="slide"
        transparent={true}
        onRequestClose={() => setShowProfile(false)}
      >
        <View style={styles.modalOverlay}>
          <TouchableOpacity
            style={styles.modalDismiss}
            activeOpacity={1}
            onPress={() => setShowProfile(false)}
          />
          <SafeAreaView edges={['bottom']} style={styles.modalContent}>
            <View style={styles.modalHandle} />
            <ScrollView showsVerticalScrollIndicator={false}>

            <View style={styles.profileHeader}>
              <View style={styles.avatarLarge}>
                <Text style={styles.avatarTextLarge}>{user?.name?.[0] || 'U'}</Text>
              </View>
              <View style={{ flex: 1 }}>
                <View style={styles.modalWordRow}>
                  <Text style={styles.profileName} numberOfLines={2}>{user?.name || 'Explorer'}</Text>
                </View>
                <Text style={styles.profilePart}>hiker • <Text style={styles.handleSub}>@{user?.username}</Text></Text>
              </View>
            </View>

            <View style={styles.statsRow}>
              <TouchableOpacity 
                style={styles.statItem}
                onPress={() => openFromProfile('/following')}
              >
                <Text style={styles.statValue}>{followingCount}</Text>
                <Text style={styles.statLabel}>Following</Text>
              </TouchableOpacity>
              <TouchableOpacity 
                style={styles.statItem}
                onPress={() => openFromProfile('/followers')}
              >
                <Text style={styles.statValue}>{followersCount}</Text>
                <Text style={styles.statLabel}>Followers</Text>
              </TouchableOpacity>
              <TouchableOpacity 
                style={styles.statItem}
                onPress={() => openFromProfile('/requests')}
              >
                <Text style={styles.statValue}>{requestCount}/{sentCount}</Text>
                <Text style={styles.statLabel}>Requests</Text>
              </TouchableOpacity>
            </View>

            <View style={styles.menuList}>
              {user?.isAdmin && (
                <View style={styles.devPortal}>
                  <Text style={styles.devTitle}>developer portal</Text>
                  <View style={styles.mockInputRow}>
                    <TextInput
                      style={[styles.mockInput, { outlineStyle: 'none' } as any]}
                      placeholder="Mock Hiker Name..."
                      value={mockName}
                      onChangeText={setMockName}
                      placeholderTextColor={Colors.textSecondary}
                    />
                    <TouchableOpacity style={styles.mockButton} onPress={handleMockLogin}>
                      <Ionicons name="swap-horizontal" size={18} color="white" />
                    </TouchableOpacity>
                  </View>
                </View>
              )}
              {user?.stravaLinked && <TouchableOpacity
                style={styles.menuItem}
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
                onPress={() => openFromProfile('/settings')}
              >
                <Ionicons name="settings-outline" size={22} color={Colors.primary} />
                <View style={styles.menuItemContent}>
                  <Text style={styles.menuItemTitle}>settings</Text>
                  <Text style={styles.menuItemSub}>Connections & Preferences</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={Colors.border} />
              </TouchableOpacity>

              <TouchableOpacity style={[styles.menuItem, { marginTop: 20 }]} onPress={signOut}>
                <Ionicons name="log-out-outline" size={22} color={Colors.error} />
                <View style={styles.menuItemContent}>
                  <Text style={[styles.menuItemTitle, { color: Colors.error }]}>sign out</Text>
                </View>
              </TouchableOpacity>
            </View>
            </ScrollView>
          </SafeAreaView>
        </View>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  navBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 24, paddingVertical: 12 },
  logoTouch: { padding: 6 },
  navRight: { flexDirection: 'row', alignItems: 'center', gap: 15 },
  profileTrigger: { padding: 6 },
  avatarMini: { width: 32, height: 32, borderRadius: 4, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, justifyContent: 'center', alignItems: 'center', position: 'relative' },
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
  scrollContent: { paddingHorizontal: 24, paddingTop: 10, paddingBottom: 40 },
  dictionaryHeader: { marginBottom: 20 },
  wordRow: { flexDirection: 'row', alignItems: 'baseline', gap: 12 },
  headerWord: { fontSize: 48, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  subheading: { color: Colors.textSecondary, fontWeight: '600' },
  headerDefinition: { fontSize: 16, color: Colors.textSecondary, marginTop: 12, lineHeight: 24, fontWeight: '300' },
  viewSwitcher: { flexDirection: 'row', marginBottom: 24, backgroundColor: Colors.surfaceSecondary, padding: 4, borderWidth: 1, borderColor: Colors.border },
  switchTab: { flex: 1, paddingVertical: 10, alignItems: 'center' },
  switchTabActive: { backgroundColor: Colors.background, elevation: 2 },
  switchText: { fontSize: 14, color: Colors.textSecondary, fontWeight: '500' },
  switchTextActive: { color: Colors.text, fontWeight: '700' },
  searchInputWrapper: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, gap: 8, marginBottom: 12 },
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  searchResults: { backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, marginBottom: 12 },
  searchResultItem: { flexDirection: 'row', alignItems: 'center', padding: 16, borderBottomWidth: 1, borderBottomColor: Colors.border },
  searchResultLink: { flex: 1, minWidth: 0, minHeight: 40, justifyContent: 'center' },
  logButton: { minHeight: 40, justifyContent: 'center', paddingHorizontal: 12, marginLeft: 12, borderWidth: 1, borderColor: Colors.primary },
  logButtonText: { color: Colors.primary, fontSize: 11, fontWeight: '800', textTransform: 'uppercase' },
  gpxButton: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, alignSelf: 'flex-start' },
  gpxButtonText: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
  resultName: { fontSize: 16, color: Colors.text, fontWeight: '600' },
  resultRating: { fontSize: 12, color: Colors.textSecondary, marginTop: 4 },
  divider: { height: 1, backgroundColor: Colors.border, marginVertical: 12, opacity: 0.5 },
  stagingAreaHeader: { marginBottom: 12, marginTop: 8 },
  stagingAreaTitle: { fontSize: 24, fontWeight: '300', color: Colors.text, letterSpacing: -0.5 },
  stagingAreaSub: { fontSize: 12, color: Colors.textSecondary, fontStyle: 'italic', marginTop: 2 },
  matchModalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.8)', justifyContent: 'center', alignItems: 'center', padding: 20 },
  matchModalContent: { backgroundColor: Colors.background, width: '100%', maxWidth: 400, padding: 24, borderWidth: 1, borderColor: Colors.border },
  matchModalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  matchModalTitle: { fontSize: 28, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  matchModalSub: { fontSize: 14, color: Colors.textSecondary, marginBottom: 20, fontStyle: 'italic' },
  matchSearchInputWrapper: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, gap: 8, marginBottom: 16 },
  matchSearchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  matchSearchResultsList: { maxHeight: 300 },
  matchResultItem: { flexDirection: 'row', alignItems: 'center', paddingVertical: 12, borderBottomWidth: 0.5, borderBottomColor: Colors.border },
  matchResultName: { fontSize: 16, color: Colors.text, fontWeight: '400' },
  noResultsText: { textAlign: 'center', color: Colors.textSecondary, marginTop: 20, fontStyle: 'italic' },
  calibrationInfo: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: Colors.surfaceSecondary,
    padding: 12,
    borderWidth: 1,
    borderColor: Colors.border,
    marginBottom: 20
  },
  calibrationInfoText: { fontSize: 12, color: Colors.textSecondary, fontWeight: '400' },
  emptyState: { alignItems: 'center', marginTop: 60, paddingHorizontal: 40 },
  emptyText: { fontSize: 18, fontWeight: '300', color: Colors.text, textAlign: 'center' },
  emptySub: { fontSize: 14, color: Colors.textSecondary, textAlign: 'center', marginTop: 10, fontWeight: '300' },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'flex-end' },
  modalDismiss: { ...StyleSheet.absoluteFillObject },
  modalContent: {
    backgroundColor: Colors.background,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    padding: 24,
    maxHeight: '90%',
    width: '100%',
    maxWidth: MAX_CONTENT_WIDTH,
    alignSelf: 'center',
  },
  modalHandle: { width: 40, height: 4, backgroundColor: Colors.border, borderRadius: 2, alignSelf: 'center', marginBottom: 24 },
  profileHeader: { flexDirection: 'row', alignItems: 'center', gap: 16, marginBottom: 30 },
  avatarLarge: { width: 64, height: 64, borderRadius: 8, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, justifyContent: 'center', alignItems: 'center' },
  avatarTextLarge: { color: Colors.text, fontSize: 24, fontWeight: '800' },
  modalWordRow: { flexDirection: 'row', alignItems: 'baseline', gap: 8 },
  profileName: { fontSize: 24, fontWeight: '800', color: Colors.text },
  profilePart: { fontSize: 12, color: Colors.primary, fontStyle: 'italic' },
  handleSub: { color: Colors.textSecondary, fontStyle: 'normal', fontWeight: '400' },
  statsRow: { flexDirection: 'row', backgroundColor: Colors.surfaceSecondary, padding: 8, marginBottom: 30, borderWidth: 1, borderColor: Colors.border },
  statItem: { flex: 1, alignItems: 'center', paddingVertical: 8 },
  statValue: { fontSize: 18, fontWeight: '800', color: Colors.text },
  statLabel: { fontSize: 12, color: Colors.textSecondary, marginTop: 4 },
  menuList: { gap: 2 },
  menuItem: { flexDirection: 'row', alignItems: 'center', padding: 16, backgroundColor: Colors.surfaceSecondary, borderRadius: 0, gap: 16 },
  menuItemContent: { flex: 1 },
  menuItemTitle: { fontSize: 16, fontWeight: '300', color: Colors.text },
  menuItemSub: { fontSize: 12, color: Colors.textSecondary, marginTop: 2 },
  devPortal: {
    padding: 16,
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
    height: 40,
    backgroundColor: Colors.background,
    borderWidth: 1,
    borderColor: Colors.border,
    paddingHorizontal: 12,
    color: Colors.text,
    fontSize: 16,
  },
  mockButton: {
    backgroundColor: Colors.primary,
    width: 40,
    height: 40,
    justifyContent: 'center',
    alignItems: 'center',
  },
  retryButton: { padding: 16 },
  retryText: { fontSize: 16, color: Colors.primary, fontWeight: '600' },
  modalClose: { width: 44, height: 44, alignItems: 'flex-end', justifyContent: 'center' },
});
