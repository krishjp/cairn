import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View, TouchableOpacity, ScrollView, ActivityIndicator, TextInput } from 'react-native';
import { useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { useLocalSearchParams } from 'expo-router';
import { CairnLogo } from '../../components/CairnLogo';
import { Screen } from '../../components/Screen';
import { ApiError } from '../../lib/api';
import { notify } from '../../lib/dialogs';
import { formatMiles } from '../../lib/format';
import { goBack } from '../../lib/navigation';

type Step = 'loading' | 'bucket' | 'compare' | 'complete' | 'error';

const BUCKETS = [
  { value: 3, title: 'peak', sub: '"I loved it" • 7.0 - 10.0', icon: 'triangle' },
  { value: 2, title: 'another hike', sub: '"I liked it" • 4.0 - 6.9', icon: 'remove' },
  { value: 1, title: 'a hill', sub: '"I didn\'t like it" • 0.0 - 3.9', icon: 'ellipse-outline' },
] as const;

export default function Ranking() {
  const { api } = useAuth();
  const { fixed_id } = useLocalSearchParams<{ fixed_id?: string }>();
  const [step, setStep] = useState<Step>('loading');
  const [hike, setHike] = useState<any>(null);
  const [opponent, setOpponent] = useState<any>(null);
  const [isFirstHike, setIsFirstHike] = useState(false);
  const [distances, setDistances] = useState<Record<number, number>>({});
  const [publicComment, setPublicComment] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  // State updates too late to stop a fast double tap from recording two votes
  const submitting = useRef(false);
  const skippedIds = useRef<number[]>([]);

  useEffect(() => {
    start();
  }, [fixed_id]);

  const start = async () => {
    setStep('loading');
    skippedIds.current = [];
    try {
      const { routes } = await api('/ranking/personal-leaderboard', { query: { limit: 1000 } });
      setDistances(Object.fromEntries(routes.map((r: any) => [r.id, r.distance_meters])));

      const pair = await api('/ranking/next-pair', { query: { fixed_route_id: fixed_id } });
      const isRanked = routes.find((r: any) => r.id === pair.route_a.id)?.is_ranked;
      if (isRanked) {
        showPair(pair);
      } else {
        setHike(pair.route_a);
        setStep('bucket');
      }
    } catch (err) {
      handleLoadError(err);
    }
  };

  const showPair = (pair: any) => {
    setHike(pair.route_a);
    setOpponent(pair.route_b ?? null);
    setIsFirstHike(pair.status === 'FIRST_HIKE');
    setStep(pair.route_b ? 'compare' : 'complete');
  };

  const handleLoadError = (err: unknown) => {
    // The API answers 404 once there is nothing useful left to compare
    if (err instanceof ApiError && err.status === 404) {
      setStep('complete');
    } else {
      console.error('Failed to load comparison:', err);
      setStep('error');
    }
  };

  const loadNextPair = async (routeId: number) => {
    try {
      showPair(
        await api('/ranking/next-pair', {
          query: { fixed_route_id: routeId, exclude_route_ids: skippedIds.current },
        })
      );
    } catch (err) {
      handleLoadError(err);
    }
  };

  /** Runs one action at a time, so repeated taps are ignored until it finishes. */
  const submit = async (action: () => Promise<void>) => {
    if (submitting.current) return;
    submitting.current = true;
    setIsSubmitting(true);
    try {
      await action();
    } catch (err: any) {
      notify("Couldn't save that", err.message);
    } finally {
      submitting.current = false;
      setIsSubmitting(false);
    }
  };

  const chooseBucket = (bucket: number) =>
    submit(async () => {
      await api('/ranking/initialize-with-bucket', {
        method: 'POST',
        query: { route_id: hike.id, bucket, public_comment: publicComment.trim() || null },
      });
      await loadNextPair(hike.id);
    });

  const vote = (winnerId: number, loserId: number) =>
    submit(async () => {
      await api('/ranking/vote', { method: 'POST', query: { winner_id: winnerId, loser_id: loserId } });
      await loadNextPair(hike.id);
    });

  const skip = () =>
    submit(async () => {
      skippedIds.current.push(opponent.id);
      await loadNextPair(hike.id);
    });

  if (step === 'loading') {
    return (
      <Screen>
        <View style={styles.centered}>
          <ActivityIndicator size="large" color={Colors.primary} />
        </View>
      </Screen>
    );
  }

  if (step === 'complete' || step === 'error') {
    const isError = step === 'error';
    return (
      <Screen>
        <NavBar />
        <View style={styles.emptyState}>
          <Ionicons
            name={isError ? 'cloud-offline-outline' : 'checkmark-done-circle-outline'}
            size={64}
            color={isError ? Colors.textSecondary : Colors.primary}
          />
          <Text style={styles.emptyTitle}>{isError ? 'something went wrong' : 'calibration complete'}</Text>
          <Text style={styles.emptySub}>
            {isError
              ? "We couldn't load your next comparison."
              : isFirstHike
                ? 'This was your first ranked hike! Rank another and you can start comparing them.'
                : 'There are no more comparisons needed for this hike right now.'}
          </Text>
          <TouchableOpacity style={styles.doneButton} onPress={isError ? start : goBack} accessibilityRole="button">
            <Text style={styles.doneButtonText}>{isError ? 'Try Again' : 'Done'}</Text>
          </TouchableOpacity>
        </View>
      </Screen>
    );
  }

  if (step === 'bucket') {
    return (
      <Screen>
        <NavBar />
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
          automaticallyAdjustKeyboardInsets
        >
          <View style={styles.header}>
            <Text style={styles.headerWord}>initial feeling</Text>
            <Text style={styles.headerPart}>noun • <Text style={styles.subheading}>first impression</Text></Text>
            <Text style={styles.headerDefinition}>
              How would you broadly categorize your experience on <Text style={{ fontWeight: '700', color: Colors.text }}>{hike.name}</Text>?
            </Text>
          </View>

          <View style={styles.commentContainer}>
            <View style={styles.commentHeaderRow}>
              <Text style={styles.commentLabel}>Public Comment</Text>
              {hike.strava_notes ? (
                <TouchableOpacity
                  style={styles.copyButton}
                  onPress={() => setPublicComment(hike.strava_notes)}
                  accessibilityRole="button"
                >
                  <Ionicons name="copy-outline" size={14} color={Colors.primary} />
                  <Text style={styles.copyButtonText}>Copy from Strava</Text>
                </TouchableOpacity>
              ) : null}
            </View>
            <TextInput
              style={[styles.commentInput, { outlineStyle: 'none' } as any]}
              placeholder="Share your thoughts on this trail..."
              placeholderTextColor={Colors.textSecondary}
              accessibilityLabel="Public comment"
              multiline
              numberOfLines={3}
              value={publicComment}
              onChangeText={setPublicComment}
            />
            {hike.strava_notes ? (
              <Text style={styles.stravaNotePreview} numberOfLines={2}>
                Strava note: "{hike.strava_notes}"
              </Text>
            ) : null}
          </View>

          <View style={styles.bucketContainer}>
            {BUCKETS.map((bucket) => (
              <TouchableOpacity
                key={bucket.value}
                style={[styles.bucketCard, isSubmitting && styles.disabled]}
                onPress={() => chooseBucket(bucket.value)}
                disabled={isSubmitting}
                accessibilityRole="button"
              >
                <View style={styles.bucketIcon}>
                  <Ionicons name={bucket.icon} size={32} color={Colors.primary} />
                </View>
                <View style={styles.bucketTextContainer}>
                  <Text style={styles.bucketTitle}>{bucket.title}</Text>
                  <Text style={styles.bucketSub}>{bucket.sub}</Text>
                </View>
                <Ionicons name="chevron-forward" size={20} color={Colors.border} />
              </TouchableOpacity>
            ))}
          </View>
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen>
      <NavBar />
      <ScrollView contentContainerStyle={styles.scrollContent}>
        <View style={styles.header}>
          <Text style={styles.headerWord}>calibration</Text>
          <Text style={styles.headerPart}>verb • <Text style={styles.subheading}>comparing experiences</Text></Text>
          <Text style={styles.headerDefinition}>Which hike did you enjoy more?</Text>
        </View>

        <View style={[styles.pair, isSubmitting && styles.disabled]}>
          <ChoiceCard
            route={hike}
            distance={distances[hike.id]}
            highlighted
            disabled={isSubmitting}
            onPress={() => vote(hike.id, opponent.id)}
          />
          <ChoiceCard
            route={opponent}
            distance={distances[opponent.id]}
            disabled={isSubmitting}
            onPress={() => vote(opponent.id, hike.id)}
          />
          <View style={styles.vsOverlay} pointerEvents="none">
            <View style={styles.vsBadge}>
              <Text style={styles.vsText}>VS</Text>
            </View>
          </View>
        </View>

        <TouchableOpacity style={styles.skipButton} onPress={skip} disabled={isSubmitting} accessibilityRole="button">
          <Text style={styles.skipText}>I'm not sure / Skip this pair</Text>
        </TouchableOpacity>
      </ScrollView>
    </Screen>
  );
}

function NavBar() {
  return (
    <View style={styles.navBar}>
      <TouchableOpacity onPress={goBack} style={styles.closeButton} accessibilityRole="button" accessibilityLabel="Close">
        <Ionicons name="close-outline" size={30} color={Colors.text} />
      </TouchableOpacity>
      <CairnLogo size={24} color={Colors.primary} />
      <View style={styles.closeButton} />
    </View>
  );
}

interface ChoiceCardProps {
  route: any;
  distance?: number;
  highlighted?: boolean;
  disabled: boolean;
  onPress: () => void;
}

function ChoiceCard({ route, distance, highlighted, disabled, onPress }: ChoiceCardProps) {
  return (
    <TouchableOpacity
      style={[styles.choiceCard, highlighted && styles.highlightedCard]}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={`I preferred ${route.name}`}
    >
      <View style={styles.cardContent}>
        <Text style={styles.trailName} numberOfLines={7}>{route.name}</Text>
        {distance ? (
          <View style={styles.metric}>
            <Ionicons name="resize-outline" size={14} color={Colors.textSecondary} />
            <Text style={styles.metricText}>{formatMiles(distance)}</Text>
          </View>
        ) : null}
      </View>
      <View style={[styles.selectPrompt, highlighted && styles.highlightedPrompt]}>
        <Text style={[styles.promptText, highlighted && { color: 'white' }]}>This one</Text>
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  centered: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: Colors.background },
  navBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 24, paddingVertical: 4 },
  closeButton: { width: 44, height: 44, justifyContent: 'center' },
  scrollContent: { flexGrow: 1, paddingBottom: 40 },
  disabled: { opacity: 0.5 },
  header: { paddingHorizontal: 24, marginBottom: 32 },
  headerWord: { fontSize: 40, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  subheading: { color: Colors.textSecondary, fontStyle: 'normal', fontWeight: '600' },
  headerDefinition: { fontSize: 15, color: Colors.textSecondary, marginTop: 12, lineHeight: 22, fontWeight: '300' },
  pair: { flexGrow: 1, flexDirection: 'row', gap: 12, paddingHorizontal: 24, minHeight: 280, maxHeight: 460 },
  choiceCard: { flex: 1, minWidth: 0, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.surface },
  highlightedCard: { borderColor: Colors.primary },
  highlightedPrompt: { backgroundColor: Colors.primary, borderTopColor: Colors.primary },
  trailName: { fontSize: 18, fontWeight: '800', color: Colors.text, textAlign: 'center', marginBottom: 16 },
  vsOverlay: { ...StyleSheet.absoluteFillObject, justifyContent: 'center', alignItems: 'center' },
  vsBadge: { width: 40, height: 40, borderRadius: 20, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.background, justifyContent: 'center', alignItems: 'center' },
  skipButton: { alignSelf: 'center', padding: 16, marginTop: 16 },
  cardContent: { flex: 1, padding: 16, justifyContent: 'center', alignItems: 'center' },
  metric: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  metricText: { fontSize: 13, color: Colors.textSecondary, fontWeight: '400' },
  selectPrompt: { 
    paddingVertical: 16, 
    borderTopWidth: 1, 
    borderTopColor: Colors.border, 
    alignItems: 'center',
    backgroundColor: Colors.surfaceSecondary
  },
  promptText: { fontSize: 11, fontWeight: '800', color: Colors.primary, textTransform: 'uppercase', letterSpacing: 1 },
  vsText: { fontSize: 10, fontWeight: '900', color: Colors.textSecondary },
  skipText: { fontSize: 14, color: Colors.textSecondary, fontWeight: '300', textDecorationLine: 'underline' },
  emptyState: { flex: 1, justifyContent: 'center', alignItems: 'center', paddingHorizontal: 40 },
  emptyTitle: { fontSize: 24, fontWeight: '300', color: Colors.text, marginTop: 24, marginBottom: 12 },
  emptySub: { fontSize: 16, color: Colors.textSecondary, textAlign: 'center', lineHeight: 24, fontWeight: '300', marginBottom: 40 },
  doneButton: { backgroundColor: Colors.primary, paddingHorizontal: 32, paddingVertical: 16, borderRadius: 0 },
  doneButtonText: { color: 'white', fontSize: 16, fontWeight: '600' },
  bucketContainer: { paddingHorizontal: 24, gap: 16 },
  bucketCard: { 
    flexDirection: 'row', 
    alignItems: 'center', 
    backgroundColor: Colors.surface, 
    borderWidth: 1, 
    borderColor: Colors.border, 
    padding: 20, 
    gap: 16 
  },
  bucketIcon: { width: 48, alignItems: 'center' },
  bucketTextContainer: { flex: 1 },
  bucketTitle: { fontSize: 20, fontWeight: '800', color: Colors.text, textTransform: 'lowercase' },
  bucketSub: { fontSize: 13, color: Colors.textSecondary, marginTop: 4, fontWeight: '300' },
  commentContainer: { paddingHorizontal: 24, marginBottom: 24 },
  commentHeaderRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  commentLabel: { fontSize: 12, fontWeight: '700', color: Colors.textSecondary, textTransform: 'uppercase', letterSpacing: 0.5 },
  commentInput: {
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 12,
    color: Colors.text,
    fontSize: 16, // Below 16px, iOS Safari zooms in on focus
    height: 88,
    textAlignVertical: 'top',
  } as any,
  copyButton: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  copyButtonText: { fontSize: 12, color: Colors.primary, fontWeight: '600' },
  stravaNotePreview: { fontSize: 11, color: Colors.textSecondary, fontStyle: 'italic', marginTop: 6 },
});
