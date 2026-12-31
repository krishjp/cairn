import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Animated, Image, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View } from 'react-native';
import { PageScroll } from '../../../components/PageScroll';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { SegmentedControl } from '../../../components/SegmentedControl';
import { useFadeIn } from '../../../hooks/useSoftSwitch';
import { Avatar } from '../../../components/Avatar';
import { LoadError } from '../../../components/LoadError';
import { LoadingBar } from '../../../components/LoadingBar';
import { useModerationItems } from '../../../components/Moderation';
import { MoreMenu } from '../../../components/MoreMenu';
import type { Photo } from '../../../components/PhotoViewer';
import { PhotoViewer } from '../../../components/PhotoViewer';
import { useIsWide } from '../../../hooks/useWide';
import { WIDE_CONTENT_WIDTH, SCROLL_EDGES, Screen } from '../../../components/Screen';
import { Colors } from '../../../constants/Colors';
import { HEADING_SCALE, Radius, Spacing } from '../../../constants/Layout';
import { useAuth } from '../../../context/AuthContext';
import { useOneAtATime } from '../../../hooks/useOneAtATime';
import { usePageTitle } from '../../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../../hooks/useReloadWhenBack';
import { timeAgo } from '../../../lib/date';
import { confirm, notify } from '../../../lib/dialogs';
import { mediaUrl } from '../../../lib/media';
import { goBack } from '../../../lib/navigation';

/** As the trail page writes scores. */
const formatRating = (rating: number) => rating.toFixed(2);

interface Profile {
  id: string;
  display_name: string | null;
  username: string;
  avatar: string | null;
  is_me: boolean;
  is_private: boolean;
  follow_status: 'pending' | 'accepted' | null;
  is_blocked: boolean;
  follows_me: boolean;
  followers: number;
  following: number;
  can_view: boolean;
  followed_by: string[];
  trails: { route_id: number; name: string; rating: number | null; is_private: boolean }[];
  reviews: { activity_id: string; trail: string; text: string; date: string; rating: number | null; has_map: boolean; is_private: boolean }[];
  photos: Photo[];
}

const TABS = ['trails', 'reviews', 'photos'] as const;
const ACROSS = 3;
const GAP = 3;

/** A hiker's page: who they are, and what they have hiked that this person may see. */
export default function UserScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState<'missing' | 'failed' | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]>('trails');
  const fade = useFadeIn(tab);
  const [viewing, setViewing] = useState<number | null>(null);
  const { isBusy, run } = useOneAtATime();
  const moderation = useModerationItems();
  const name = profile?.display_name || profile?.username || 'Hiker';
  usePageTitle(profile ? name : 'Hiker');

  const load = useCallback(async () => {
    try {
      setProfile(await api<Profile>(`/users/${id}/profile`));
      setError(null);
    } catch (e: any) {
      setError(e.status === 404 || e.status === 422 ? 'missing' : 'failed');
    }
  }, [api, id]);
  // Again on coming back, as a hike or a follow may have changed
  useFocusEffect(
    useCallback(() => {
      load();
    }, [load])
  );
  useReloadWhenBack(error === 'failed', load);

  // One full-screen view goes before the next page comes
  const leaving = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => clearTimeout(leaving.current ?? undefined), []);
  const openReview = (photo: Photo) => {
    setViewing(null);
    leaving.current = setTimeout(() => router.push(`/hike/${photo.hike}`), 600);
  };

  const toggleFollow = async (p: Profile) => {
    const warning = `You'll stop following ${name}. If their account is private, you'd have to ask again.`;
    if (p.follow_status === 'accepted' && !(await confirm(`Unfollow ${name}?`, warning, 'Unfollow'))) return;
    if (p.follow_status === 'pending' && !(await confirm(`Cancel your request to ${name}?`, "They won't see it any more.", 'Cancel request'))) return;
    try {
      if (p.follow_status) {
        // Cancelling must not undo a follow that was approved meanwhile
        await api(`/users/unfollow/${p.id}`, { method: 'POST', query: { pending_only: p.follow_status === 'pending' } });
      } else {
        await api(`/users/follow/${p.id}`, { method: 'POST' });
      }
      await load();
    } catch (e: any) {
      notify('Something went wrong', e.message);
    }
  };

  const unblock = async () => {
    try {
      await api(`/blocks/${id}`, { method: 'DELETE' });
      await load();
    } catch (e: any) {
      notify('Couldn’t unblock them', e.message);
    }
  };

  const followLabel = (p: Profile) =>
    p.follow_status === 'accepted' ? 'Following' : p.follow_status === 'pending' ? 'Requested' : p.follows_me ? 'Follow back' : 'Follow';
  // On a wide window the grid lines up with the rest of the page, four to a row
  const isWide = useIsWide();
  const across = isWide ? ACROSS + 1 : ACROSS;
  const inset = isWide ? Spacing.screen : 0;
  const size = Math.floor((Math.min(width, WIDE_CONTENT_WIDTH) - inset * 2 - GAP * (across - 1)) / across);

  const counts = (p: Profile) =>
    (['followers', 'following'] as const).map((kind) => (
      <TouchableOpacity
        key={kind}
        style={styles.count}
        // Only one's own lists can be opened
        onPress={() => router.push(`/${kind}`)}
        disabled={!p.is_me}
        accessibilityRole={p.is_me ? 'link' : undefined}
        accessibilityLabel={`${p[kind]} ${kind}`}
      >
        <Text style={styles.countNumber}>{p[kind]}</Text>
        <Text style={styles.countLabel}>{kind}</Text>
      </TouchableOpacity>
    ));

  return (
    <Screen wide edges={SCROLL_EDGES}>
      <View style={styles.topRow}>
        <TouchableOpacity style={styles.back} onPress={goBack} accessibilityRole="button" accessibilityLabel="Go back">
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        {profile && !profile.is_me && !profile.is_blocked && (
          <View style={styles.menu}>
            <MoreMenu title={name} items={moderation({ userId: profile.id, name }, load)} />
          </View>
        )}
      </View>
      {error === 'missing' ? (
        <Text style={styles.empty}>This hiker isn't here.</Text>
      ) : error && !profile ? (
        <LoadError message="Couldn't load this page." onRetry={load} />
      ) : !profile ? (
        <LoadingBar style={styles.loading} />
      ) : (
        <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + Spacing.section }} showsVerticalScrollIndicator={false}>
          <View style={styles.head}>
            <Avatar name={name} picture={profile.avatar} style={styles.avatar} textStyle={styles.avatarText} />
            <Text style={styles.name} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{name}</Text>
            <Text style={styles.handle}>
              @{profile.username}
              {profile.follows_me ? ' • Follows you' : ''}
            </Text>
            <View style={styles.counts}>
              {counts(profile)}
              {!profile.is_me && !profile.is_blocked && (
                <TouchableOpacity
                  style={[styles.follow, !profile.follow_status && styles.followPrimary]}
                  onPress={() => !isBusy && run(() => toggleFollow(profile))}
                  accessibilityRole="button"
                >
                  <Text style={[styles.followText, !profile.follow_status && { color: Colors.onPrimary }]}>{followLabel(profile)}</Text>
                </TouchableOpacity>
              )}
            </View>
            {profile.followed_by.length > 0 && (
              <Text style={styles.known}>
                Followed by {profile.followed_by.slice(0, 2).join(', ')}
                {profile.followed_by.length > 2 ? ` and ${profile.followed_by.length - 2} more` : ''}
              </Text>
            )}
          </View>

          {profile.is_blocked ? (
            <View style={styles.locked}>
              <Text style={styles.empty}>You’ve blocked {name}.</Text>
              <TouchableOpacity style={[styles.follow, styles.unblock]} onPress={() => !isBusy && run(unblock)} accessibilityRole="button">
                <Text style={styles.followText}>Unblock</Text>
              </TouchableOpacity>
            </View>
          ) : !profile.can_view ? (
            <View style={styles.locked}>
              <Ionicons name="lock-closed-outline" size={28} color={Colors.textSecondary} />
              <Text style={styles.empty}>This account is private. Once they approve you, you'll see their hikes.</Text>
            </View>
          ) : (
            <>
              <SegmentedControl
                style={styles.tabs}
                options={TABS.map((each) => ({ value: each, label: `${each[0].toUpperCase()}${each.slice(1)} ${profile[each].length}` }))}
                value={tab}
                onChange={setTab}
              />

              <Animated.View style={{ opacity: fade }}>
              {profile[tab].length === 0 ? (
                <Text style={styles.empty}>No {tab} to show yet.</Text>
              ) : tab === 'trails' ? (
                profile.trails.map((trail) => (
                  <TouchableOpacity key={trail.route_id} style={styles.card} onPress={() => router.push(`/route/${trail.route_id}`)} accessibilityRole="link">
                    <View style={styles.cardRow}>
                      <Text style={styles.cardTitle} numberOfLines={2}>{trail.name}</Text>
                      {trail.rating !== null && <Text style={styles.score}>{formatRating(trail.rating)}</Text>}
                    </View>
                    {trail.is_private && <Text style={styles.cardNote}>Friends only</Text>}
                  </TouchableOpacity>
                ))
              ) : tab === 'reviews' ? (
                profile.reviews.map((review) => (
                  <TouchableOpacity key={review.activity_id} style={styles.card} onPress={() => router.push(`/hike/${review.activity_id}`)} accessibilityRole="link">
                    <Text style={styles.cardTitle} numberOfLines={2}>{review.trail}</Text>
                    <Text style={styles.cardNote}>
                      {timeAgo(review.date)}
                      {review.is_private ? ' • Friends only' : ''}
                      {review.has_map ? ' • Map' : ''}
                    </Text>
                    <Text style={styles.cardText}>"{review.text}"</Text>
                  </TouchableOpacity>
                ))
              ) : (
                <View style={[styles.grid, { paddingHorizontal: inset }]}>
                  {profile.photos.map((photo, at) => (
                    <TouchableOpacity key={photo.url} onPress={() => setViewing(at)} accessibilityRole="imagebutton" accessibilityLabel={`Photo ${at + 1}`}>
                      <Image source={{ uri: mediaUrl(photo.url) }} style={{ width: size, height: size }} resizeMode="cover" />
                    </TouchableOpacity>
                  ))}
                </View>
              )}
              </Animated.View>
            </>
          )}
        </PageScroll>
      )}
      <PhotoViewer
        photos={(profile?.photos ?? []).map((photo) => ({ ...photo, url: mediaUrl(photo.url) }))}
        index={viewing}
        onChange={(index) => setViewing((open) => (open === null ? null : index))}
        onClose={() => setViewing(null)}
        onOpenReview={openReview}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  unblock: { alignSelf: 'center', marginLeft: 0 },
  topRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  menu: { marginRight: Spacing.screen - 12, marginTop: 8 },
  back: { width: 44, height: 44, justifyContent: 'center', marginLeft: Spacing.screen, marginTop: 4 },
  loading: { marginTop: 40 },
  head: { paddingHorizontal: Spacing.screen, paddingBottom: Spacing.section },
  avatar: { width: 96, height: 96, borderRadius: Radius.card, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, alignItems: 'center', justifyContent: 'center', marginBottom: 16 },
  avatarText: { color: Colors.text, fontSize: 40, fontWeight: '700' },
  name: { fontSize: 36, color: Colors.text, fontWeight: '300', letterSpacing: -0.5 },
  handle: { fontSize: 14, color: Colors.textSecondary, marginTop: 4 },
  counts: { flexDirection: 'row', alignItems: 'center', gap: 24, marginTop: 16 },
  count: { minHeight: 44, minWidth: 44, justifyContent: 'center' },
  countNumber: { fontSize: 20, color: Colors.text, fontWeight: '600' },
  countLabel: { fontSize: 12, color: Colors.textSecondary },
  follow: { marginLeft: 'auto', minHeight: 44, justifyContent: 'center', paddingHorizontal: 22, borderRadius: 22, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.surfaceSecondary },
  followPrimary: { backgroundColor: Colors.primary, borderColor: Colors.primary },
  followText: { color: Colors.text, fontSize: 15, fontWeight: '600' },
  known: { fontSize: 13, color: Colors.textSecondary, marginTop: 12 },
  locked: { alignItems: 'center', gap: 8, paddingHorizontal: Spacing.screen, marginTop: Spacing.section },
  tabs: { marginBottom: 12, marginHorizontal: Spacing.screen },
  empty: { color: Colors.textSecondary, fontSize: 14, textAlign: 'center', paddingHorizontal: Spacing.screen, marginTop: 12 },
  card: { marginHorizontal: Spacing.screen, marginBottom: 10, padding: Spacing.card, borderRadius: Radius.card, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.surface },
  cardRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  cardTitle: { flex: 1, color: Colors.text, fontSize: 16 },
  score: { color: Colors.primary, fontSize: 16, fontWeight: '700' },
  cardNote: { color: Colors.textSecondary, fontSize: 12, marginTop: 4 },
  cardText: { color: Colors.text, fontSize: 14, fontStyle: 'italic', marginTop: 8 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: GAP },
});
