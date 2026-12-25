import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import { StyleSheet, Text, View, TouchableOpacity, ScrollView, Animated, Pressable, Easing, Platform } from 'react-native';
import { Redirect, router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { CairnLogo } from '../components/CairnLogo';
import { Ionicons } from '@expo/vector-icons';
import { MAX_CONTENT_WIDTH, SCROLL_EDGES, Screen } from '../components/Screen';
import { apiRequest } from '../lib/api';
import { LoadingBar } from '../components/LoadingBar';
import { loadFirstFeed } from '../lib/firstFeed';
import { LoadError } from '../components/LoadError';
import { RecordingBanner } from '../components/RecordingBanner';
import { Radius, Spacing } from '../constants/Layout';
import { useIsOffline } from '../hooks/useIsOffline';
import { usePageTitle } from '../hooks/usePageTitle';
import { useReloadWhenBack } from '../hooks/useReloadWhenBack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { HEADING_SCALE } from '../constants/Layout';

/** How long the intro stays at least, signed in or not, unless it is tapped. */
const SPLASH_MS = 2500;
/** With a bad signal it goes on without the next page's content, so that hikers can still record. */
const MAX_SPLASH_MS = 8000;

export default function Home() {
  const [showSplash, setShowSplash] = useState(true);
  const [isSplashShown, setIsSplashShown] = useState(false);
  const [hasSeenIntro, setHasSeenIntro] = useState(false);
  const [isNextPageReady, setIsNextPageReady] = useState(false);
  const { user, isLoading, api } = useAuth();
  const insets = useSafeAreaInsets();
  const isOffline = useIsOffline();
  const fadeAnim = useRef(new Animated.Value(1)).current;
  const progress = useRef(new Animated.Value(0)).current;
  const [trendingRoutes, setTrendingRoutes] = useState<any[]>([]);
  const [isTrendingLoading, setIsTrendingLoading] = useState(true);
  const [hasTrendingError, setHasTrendingError] = useState(false);

  usePageTitle('The social trail network');

  // Counted from when it is on screen, since a phone can take a while to get there
  useEffect(() => {
    if (!isSplashShown) return;
    // Nearly there when the intro is over, and then waits for the rest
    Animated.timing(progress, { toValue: 0.9, duration: SPLASH_MS, easing: Easing.out(Easing.quad), useNativeDriver: true }).start();
    const seen = setTimeout(() => setHasSeenIntro(true), SPLASH_MS);
    const tooLong = setTimeout(() => setIsNextPageReady(true), MAX_SPLASH_MS);
    return () => {
      clearTimeout(seen);
      clearTimeout(tooLong);
    };
  }, [isSplashShown]);

  // Loads the page after the intro meanwhile. If that fails, the page says so itself.
  useEffect(() => {
    // Signing in later, on the page above this one, loads its own
    if (isLoading || (user && !showSplash)) return;
    const loading = user ? loadFirstFeed(user.id, api).catch(() => {}) : fetchTrending();
    loading.finally(() => setIsNextPageReady(true));
    // The session can turn out to have expired meanwhile
  }, [isLoading, user?.id]);

  // Without a connection, or on a very slow one, the next page is better off showing that itself
  const isDone = hasSeenIntro && (isNextPageReady || isOffline) && !isLoading;
  useEffect(() => {
    if (!isDone) return;
    Animated.sequence([
      Animated.timing(progress, { toValue: 1, duration: 200, useNativeDriver: true }),
      Animated.timing(fadeAnim, { toValue: 0, duration: 400, useNativeDriver: true }),
    ]).start(() => setShowSplash(false));
  }, [isDone]);

  const fetchTrending = async () => {
    setIsTrendingLoading(true);
    setHasTrendingError(false);
    try {
      setTrendingRoutes(await apiRequest('/ranking/trending', { query: { limit: 3 } }));
    } catch (err) {
      console.error("Failed to fetch trending:", err);
      setHasTrendingError(true);
    } finally {
      setIsTrendingLoading(false);
    }
  };

  useReloadWhenBack(hasTrendingError && !user, () => fetchTrending());

  if (showSplash) {
    return (
      <Animated.View style={[styles.splashContainer, { opacity: fadeAnim }]} onLayout={() => setIsSplashShown(true)}>
        <Pressable style={styles.splashContent} onPress={() => setHasSeenIntro(true)} accessibilityLabel="Skip intro">
          <CairnLogo size={120} color={Colors.primary} />

          <View style={styles.definitionContainer}>
            <View style={styles.wordRow}>
              <Text style={styles.word} maxFontSizeMultiplier={HEADING_SCALE}>cairn</Text>
              <Text style={styles.phonetic}>/keərn/</Text>
            </View>
            <Text style={styles.partOfSpeech}>noun</Text>
            <Text style={styles.definition}>
              a mound of rough stones built as a memorial or landmark, typically on a hilltop or skyline.
            </Text>
          </View>
          <LoadingBar progress={progress} style={styles.splashBar} />
        </Pressable>
      </Animated.View>
    );
  }

  if (user) {
    return <Redirect href="/dashboard" />;
  }

  return (
    // No fade-in: on a slow phone it can finish before this is on screen, which then stays invisible
    <View style={styles.container}>
      <Screen edges={SCROLL_EDGES}>
        <RecordingBanner />
        <ScrollView contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 40 }]} showsVerticalScrollIndicator={false}>
          {/* Minimal Nav */}
          <View style={styles.navBar}>
            <CairnLogo size={32} color={Colors.primary} />
            <TouchableOpacity onPress={() => router.push('/auth/email')} style={styles.textButton} accessibilityRole="button">
              <Text style={styles.loginText}>Sign In</Text>
            </TouchableOpacity>
          </View>

          {/* Hero Section - Dictionary Style */}
          <View style={styles.heroSection}>
            <View style={styles.heroWordRow}>
              <Text style={styles.heroWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>cairn</Text>
            </View>
            <Text style={styles.heroPart}>noun • <Text style={styles.heroSubheading}>The social trail network.</Text></Text>
            <Text style={styles.heroDefinition}>
              a platform where mountain lovers track activities, challenge friends, and collectively rank the world's most iconic trails.
            </Text>
          </View>

          {/* Primary CTA */}
          <View style={styles.actionContainer}>
            <TouchableOpacity
              style={styles.beginButton}
              onPress={() => router.push('/auth/email')}
              accessibilityRole="button"
            >
              <Ionicons name="mail-outline" size={20} color={Colors.text} />
              <Text style={styles.beginButtonText}>Begin with email</Text>
            </TouchableOpacity>
            {/* Needs no account and no signal, so it must be reachable while sign-in can't finish */}
            {Platform.OS !== 'web' && (
              <TouchableOpacity onPress={() => router.push('/record')} style={styles.textButton} accessibilityRole="button">
                <Text style={styles.loginText}>Record a hike</Text>
              </TouchableOpacity>
            )}
          </View>

          <View style={styles.divider} />

          {/* Preview Section */}
          <View style={styles.previewSection}>
            <View style={styles.previewHeader}>
              <Text style={styles.previewTitle} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>trending</Text>
              <Text style={styles.previewSub}>noun • <Text style={styles.subheading}>Global Peaks</Text></Text>
            </View>

            <View style={styles.previewList}>
              {isTrendingLoading ? (
                <LoadingBar />
              ) : hasTrendingError ? (
                <LoadError message="Couldn't load trending trails. Check your connection." onRetry={fetchTrending} />
              ) : trendingRoutes.length > 0 ? (
                trendingRoutes.map((route, index) => (
                  <PreviewItem 
                    key={route.id} 
                    rank={index + 1} 
                    name={route.name.toLowerCase()} 
                    rating={route.global_rating} 
                  />
                ))
              ) : (
                <Text style={styles.emptyText}>Trails are being ranked...</Text>
              )}
            </View>

          </View>
        </ScrollView>
      </Screen>
    </View>
  );
}

function PreviewItem({ rank, name, rating }: { rank: number; name: string; rating: number }) {
  return (
    <View style={styles.previewItem}>
      <View style={styles.previewItemInfo}>
        <Text style={styles.rankText}>{rank}.</Text>
        <Text style={styles.trailName} numberOfLines={3}>{name}</Text>
      </View>
      <View style={styles.ratingBadge}>
        <Text style={styles.ratingText}>{rating.toFixed(2)} rating</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: Colors.background,
  },
  splashContainer: {
    flex: 1,
    backgroundColor: Colors.background,
    justifyContent: 'center',
    alignItems: 'center',
  },
  splashContent: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    width: '80%',
    maxWidth: MAX_CONTENT_WIDTH / 2,
  },
  definitionContainer: {
    marginTop: 40,
    width: '100%',
  },
  splashBar: {
    marginTop: 48,
  },
  wordRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
  },
  word: {
    fontSize: 42,
    fontWeight: '300',
    color: Colors.text,
    letterSpacing: -1,
  },
  phonetic: {
    fontSize: 18,
    color: Colors.textSecondary,
    marginLeft: 12,
    fontWeight: '300',
  },
  partOfSpeech: {
    fontSize: 14,
    color: Colors.primary,
    marginTop: 8,
    fontStyle: 'italic',
    fontWeight: '400',
  },
  definition: {
    fontSize: 16,
    color: Colors.textSecondary,
    marginTop: 12,
    lineHeight: 26,
    fontWeight: '300',
    letterSpacing: 0.2,
  },
  textButton: {
    minHeight: 44,
    justifyContent: 'center',
  },
  navBar: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: Spacing.screen,
    paddingVertical: 12,
  },
  loginText: {
    color: Colors.primary,
    fontSize: 16,
    fontWeight: '600',
  },
  scrollContent: {
    paddingBottom: 40,
  },
  heroSection: {
    paddingHorizontal: Spacing.screen,
    paddingTop: 40,
    paddingBottom: 30,
  },
  heroWordRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: 12,
  },
  heroWord: {
    fontSize: 56,
    fontWeight: '300',
    color: Colors.text,
    letterSpacing: -2,
  },
  heroPart: {
    fontSize: 15,
    color: Colors.primary,
    fontStyle: 'italic',
    marginTop: 4,
  },
  heroSubheading: {
    color: Colors.textSecondary,
    fontStyle: 'normal',
    fontWeight: '600',
  },
  heroDefinition: {
    fontSize: 18,
    color: Colors.textSecondary,
    marginTop: 16,
    lineHeight: 28,
    fontWeight: '300',
  },
  actionContainer: {
    paddingHorizontal: Spacing.screen,
    marginTop: 20,
    marginBottom: 40,
  },
  beginButton: {
    backgroundColor: Colors.surface,
    flexDirection: 'row',
    height: 64,
    borderRadius: Radius.control,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: Colors.border,
    gap: 12,
  },
  beginButtonText: {
    color: Colors.text,
    fontSize: 18,
    fontWeight: '700',
  },
  divider: {
    height: 1,
    backgroundColor: Colors.border,
    marginHorizontal: Spacing.screen,
    marginBottom: 40,
  },
  previewSection: {
    paddingHorizontal: Spacing.screen,
  },
  previewHeader: {
    marginBottom: 24,
  },
  previewTitle: {
    fontSize: 32,
    fontWeight: '300',
    color: Colors.text,
    letterSpacing: -1,
  },
  previewSub: {
    fontSize: 14,
    color: Colors.primary,
    fontStyle: 'italic',
    marginTop: 2,
  },
  subheading: {
    color: Colors.textSecondary,
    fontStyle: 'normal',
    fontWeight: '600',
  },
  previewList: {
    gap: Spacing.gap,
  },
  previewItem: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 12,
    backgroundColor: Colors.surface,
    padding: Spacing.card,
    borderRadius: Radius.card,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  previewItemInfo: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  rankText: {
    fontSize: 20,
    fontWeight: '800',
    color: Colors.primary,
  },
  trailName: {
    flex: 1,
    fontSize: 18,
    fontWeight: '300',
    color: Colors.text,
  },
  ratingBadge: {
    backgroundColor: 'rgba(67, 160, 71, 0.1)',
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: Radius.control,
    borderWidth: 1,
    borderColor: 'rgba(67, 160, 71, 0.2)',
  },
  ratingText: {
    color: Colors.primary,
    fontWeight: '800',
    fontSize: 13,
  },
  emptyText: {
    fontSize: 16,
    color: Colors.textSecondary,
    textAlign: 'center',
    marginTop: 20,
    fontStyle: 'italic',
  },
});
