import React, { useEffect, useRef, useState } from 'react';
import { Keyboard, Platform, StyleSheet, Text, View, TouchableOpacity, TextInput } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { Ionicons } from '@expo/vector-icons';
import { router, useLocalSearchParams } from 'expo-router';
import { OmettoLogo } from '../../components/OmettoLogo';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { ApiError } from '../../lib/api';
import { type HikeNow, isNoAnswer, type Version, versionOf } from '../../lib/pendingReviews';
import { addRecordingToHikes } from '../../lib/reviewRecording';
import { addReview, removeReview, useReviews } from '../../lib/reviewQueue';
import { notify } from '../../lib/dialogs';
import { formatMiles } from '../../lib/format';
import { goBack } from '../../lib/navigation';
import { hiddenScoresText } from '../../lib/scores';
import { trailDistance } from '../../lib/sections';
import { storage } from '../../lib/storage';
import { DISMISS_KEYBOARD, BUTTON_TEXT, Radius, Spacing } from '../../constants/Layout';
import { useFocusBorder } from '../../hooks/useFocusBorder';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { HEADING_SCALE } from '../../constants/Layout';
import { LoadingBar } from '../../components/LoadingBar';
import { DEVICE, IS_IPAD } from '../../lib/device';

type Step = 'loading' | 'bucket' | 'compare' | 'complete' | 'error' | 'kept';

// The browser doesn't send later, so it only says that saving failed
const CAN_KEEP = Platform.OS !== 'web';

const BUCKETS = [
  { value: 3, title: 'peak', sub: '"I loved it" • 7.0 - 10.0', icon: 'triangle' },
  { value: 2, title: 'another hike', sub: '"I liked it" • 4.0 - 6.9', icon: 'remove' },
  { value: 1, title: 'a hill', sub: '"I didn\'t like it" • 0.0 - 3.9', icon: 'ellipse-outline' },
] as const;

// The server's limit for a review
const COMMENT_LIMIT = 2000;

const AUDIENCES = [
  { isPrivate: false, label: 'Everyone', icon: 'earth' },
  { isPrivate: true, label: 'Friends only', icon: 'people' },
] as const;

/** What to say once ranking is done. */
interface Summary {
  /** The hike just ranked, if it is. */
  hike: any;
  showScores: boolean;
  remaining: number;
  /** Another hike still waiting to be ranked. */
  next: any;
}

/** What was typed and not saved. Older versions kept the words alone. */
function readDraft(stored: string | null): { text: string; base?: Version } | null {
  if (stored === null) return null;
  try {
    const draft = JSON.parse(stored);
    if (typeof draft?.text === 'string') return draft;
  } catch {}
  return { text: stored };
}

export default function Ranking() {
  const { api, user } = useAuth();
  usePageTitle('Compare');
  const insets = useSafeAreaInsets();
  const bottomPadding = { paddingBottom: insets.bottom + 40 };
  // `logged` is set when arriving from logging a hike, `again` to change a rating
  // `activity_id` is the hike being reviewed; without it, the one last reviewed
  // `recording` is one not sent yet, and `compare` asks only the questions, about a review already sent
  const { fixed_id, activity_id, logged, again, recording, name, compare } = useLocalSearchParams<{ fixed_id?: string; activity_id?: string; logged?: string; again?: string; recording?: string; name?: string; compare?: string }>();
  /** The review being written over, to tell later whether it changed meanwhile. */
  const base = useRef<Version | undefined>(undefined);
  // Typed before the review changed somewhere else, so not put over the newer words
  const [olderDraft, setOlderDraft] = useState<string | null>(null);
  const reviews = useReviews();
  // Another hike on a ranked trail gets a review of its own, so nothing is "kept"
  const [isNewReview, setIsNewReview] = useState(false);
  // The trail was ranked before: ask again, keeping what was said last time
  const [isAgain, setIsAgain] = useState(false);
  const [wasJustLogged, setWasJustLogged] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);
  // The comment as last saved, so only unsaved typing is kept as a draft
  const savedComment = useRef('');
  const commentFocus = useFocusBorder();
  const [isTyping, setIsTyping] = useState(false);
  const [step, setStep] = useState<Step>('loading');
  const [hike, setHike] = useState<any>(null);
  const [opponent, setOpponent] = useState<any>(null);
  const [isFirstHike, setIsFirstHike] = useState(false);
  /** The user's own hikes by trail, to help recall the ones being compared. */
  const [history, setHistory] = useState<Record<number, any>>({});
  const [publicComment, setPublicComment] = useState('');
  /** Whether only friends will see this ranking, and what was saved last time. */
  const [isPrivate, setIsPrivate] = useState(false);
  const savedPrivate = useRef(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // State updates too late to stop a fast double tap from recording two votes
  const submitting = useRef(false);
  const skippedIds = useRef<number[]>([]);

  // Not on `logged`, which is cleared once read
  useEffect(() => {
    start();
  }, [fixed_id, activity_id, recording]);

  // Nothing is typed on the error page, and starting again only reads
  useReloadWhenBack(step === 'error', () => start());

  const draftKey = (routeId?: number | string) => `cairn.draft.${user?.id}.${recording ? `recording-${recording}` : activity_id ?? routeId}`;

  const changeComment = (text: string) => {
    setPublicComment(text);
    const saving = text === savedComment.current ? storage.remove(draftKey(hike.id)) : storage.set(draftKey(hike.id), JSON.stringify({ text, base: base.current }));
    saving.catch((e) => console.error('Failed to keep the draft:', e));
  };

  const start = async () => {
    setStep('loading');
    skippedIds.current = [];
    setIsAgain(false);
    setIsNewReview(false);
    setSummary(null);
    setPublicComment('');
    savedComment.current = '';
    setIsPrivate(user?.isPrivate ?? false);
    setWasJustLogged(Boolean(logged));
    setOlderDraft(null);
    base.current = undefined;
    const waiting = reviews.find((each) => !each.sentRouteId && (activity_id ? each.activityId === activity_id : !!recording && each.sessionId === Number(recording)));
    const stored = fixed_id || recording ? await storage.get(draftKey(fixed_id)).catch(() => null) : null;
    const kept = readDraft(stored);
    let routes: any[] = [];
    let reviewed: (HikeNow & Record<string, any>) | null = null;
    if (recording) {
      base.current = { text: null, at: null };
      setPublicComment(waiting?.comment ?? kept?.text ?? '');
      if (waiting) setIsPrivate(waiting.isPrivate);
      setHike({ name: name || 'this hike' });
      setStep('bucket');
      return;
    }
    try {
      ({ routes } = await api('/ranking/personal-leaderboard', { query: { limit: 1000 } }));
      setHistory(Object.fromEntries(routes.map((r: any) => [r.id, r])));
      if (compare) {
        reviews.filter((each) => each.sentRouteId && each.activityId === activity_id).forEach((each) => removeReview(each.id));
        return loadNextPair(Number(fixed_id));
      }
      // Read once: left in the address, a reload would say the hike was added again
      if (logged) router.setParams({ logged: undefined });

      const before = routes.find((r: any) => String(r.id) === fixed_id && r.is_ranked);
      // What was said of this hike in particular
      reviewed = activity_id ? await api(`/activities/${activity_id}`) : null;
      if (reviewed) base.current = versionOf(reviewed);
      // A review still waiting to be sent is newer than any draft
      const isOlder = !!kept?.base && !!base.current && (kept.base.at !== base.current.at || kept.base.text !== base.current.text);
      if (isOlder && !waiting) setOlderDraft(kept!.text);
      const draft = waiting?.comment ?? (isOlder ? null : kept?.text ?? null);
      if (before && (activity_id || logged || again || draft !== null)) {
        const isNew = reviewed !== null && !reviewed.is_reviewed;
        setIsNewReview(isNew);
        setIsAgain(!isNew);
        savedComment.current = isNew ? '' : (reviewed ? reviewed.review : before.public_comment) ?? '';
        savedPrivate.current = before.is_private;
        setIsPrivate(waiting?.isPrivate ?? before.is_private);
        setPublicComment(draft ?? savedComment.current);
        // The level marked "now" is the trail's, which isn't this one review's
        setHike({ ...before, strava_notes: before.notes, bucket: reviewed ? undefined : before.bucket });
        setStep('bucket');
        return;
      }

      const pair = await api('/ranking/next-pair', { query: { fixed_route_id: fixed_id } });
      const isRanked = routes.find((r: any) => r.id === pair.route_a.id)?.is_ranked;
      if (isRanked) {
        showPair(pair);
      } else {
        setPublicComment(draft ?? '');
        setHike(pair.route_a);
        setStep('bucket');
      }
    } catch (err) {
      // Without a connection the review can still be written, and sent later
      if (CAN_KEEP && activity_id && !compare && err instanceof ApiError && isNoAnswer(err.status)) {
        const trail = routes.find((r: any) => String(r.id) === fixed_id);
        savedComment.current = reviewed?.review ?? '';
        setIsAgain(Boolean(reviewed?.is_reviewed));
        setPublicComment(waiting?.comment ?? kept?.text ?? savedComment.current);
        if (waiting) setIsPrivate(waiting.isPrivate);
        setHike({ id: Number(fixed_id), name: trail?.name ?? reviewed?.trail?.name ?? 'this trail' });
        setStep('bucket');
      } else {
        handleLoadError(err);
      }
    }
  };

  /** Keeps the review on the phone, to send once Ometto can be reached. */
  const keepForLater = async (bucket: number | undefined, wasTried: boolean) => {
    addReview({
      userId: user!.id,
      ...(recording ? { sessionId: Number(recording) } : { activityId: activity_id }),
      trailName: hike.name === 'this hike' || hike.name === 'this trail' ? null : hike.name,
      bucket,
      comment: publicComment.trim(),
      isPrivate,
      base: base.current,
      wasTried,
    });
    if (recording) {
      // The review needs the hike, so saving one adds the recording to the hikes
      addRecordingToHikes(Number(recording), user!.id, api);
    }
    await storage.remove(draftKey(hike.id)).catch(() => {});
    setStep('kept');
  };

  /** Sends now if it can, else keeps it on the phone. */
  const saveOrKeep = async (bucket: number | undefined, send: () => Promise<unknown>) => {
    if (recording) return keepForLater(bucket, false);
    try {
      await send();
    } catch (err) {
      if (!CAN_KEEP || !activity_id || !(err instanceof ApiError) || !isNoAnswer(err.status)) throw err;
      await keepForLater(bucket, true);
      return false;
    }
    // This one is newer than any still waiting
    reviews.filter((each) => each.activityId === activity_id).forEach((each) => removeReview(each.id));
    await storage.remove(draftKey(hike.id)).catch(() => {});
    return true;
  };

  const showPair = (pair: any) => {
    setHike(pair.route_a);
    setOpponent(pair.route_b ?? null);
    setIsFirstHike(pair.status === 'FIRST_HIKE');
    if (pair.route_b) setStep('compare');
    else finish(pair.route_a.id);
  };

  const finish = async (routeId: number | string | undefined) => {
    try {
      const data = await api('/ranking/personal-leaderboard', { query: { limit: 1000 } });
      const ranked = data.routes.find((r: any) => String(r.id) === String(routeId) && r.is_ranked);
      setSummary({
        hike: ranked,
        showScores: data.show_scores,
        remaining: data.hikes_until_scores,
        next: data.routes.find((r: any) => !r.is_ranked),
      });
    } catch (err) {
      console.error('Failed to load the result:', err);
    }
    setStep('complete');
  };

  const handleLoadError = (err: unknown) => {
    // The API answers 404 once there is nothing useful left to compare
    if (err instanceof ApiError && err.status === 404) {
      finish(fixed_id);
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
      const comment = publicComment.trim();
      const isSent = await saveOrKeep(bucket, () =>
        api('/ranking/initialize-with-bucket', {
          method: 'POST',
          query: { route_id: hike.id, bucket, update: isAgain, ...(activity_id && { activity_id }) },
          body: { public_comment: comment, is_private: isPrivate },
        })
      );
      if (isSent) await loadNextPair(hike.id);
    });

  const hasChanges = publicComment.trim() !== savedComment.current.trim() || isPrivate !== savedPrivate.current;

  /** Only the review or who sees it changes: the score and past comparisons stay. */
  const keepRating = () =>
    submit(async () => {
      if (!hasChanges) {
        await storage.remove(draftKey(hike.id)).catch(() => {});
        return finish(hike.id);
      }
      const isSent = await saveOrKeep(undefined, () =>
        api(`/ranking/comment/${hike.id}`, {
          method: 'PUT',
          query: activity_id ? { activity_id } : undefined,
          body: { public_comment: publicComment, is_private: isPrivate },
        })
      );
      if (isSent) await finish(hike.id);
    });

  const vote = (winnerId: number, loserId: number) =>
    submit(async () => {
      await api('/ranking/vote', { method: 'POST', query: { winner_id: winnerId, loser_id: loserId, pinned_id: hike.id } });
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
          <LoadingBar />
        </View>
      </Screen>
    );
  }

  if (step === 'kept') {
    return (
      <Screen edges={SCROLL_EDGES}>
        <NavBar />
        <PageScroll contentContainerStyle={[styles.emptyState, bottomPadding]}>
          <Ionicons name={IS_IPAD ? 'tablet-portrait-outline' : 'phone-portrait-outline'} size={64} color={Colors.primary} />
          <Text style={styles.emptyTitle} accessibilityRole="header">saved on this {DEVICE}</Text>
          <Text style={styles.emptySub}>Ometto sends your review once it can be reached, with the app open. You can rank it against your other hikes then.</Text>
          <DoneButton label="Done" onPress={goBack} />
        </PageScroll>
      </Screen>
    );
  }

  if (step === 'complete' || step === 'error') {
    const isError = step === 'error';
    const saved = summary?.hike;
    const next = summary?.next;
    let message = "There's nothing to compare for this hike right now.";
    if (isError) message = "We couldn't load your next comparison.";
    else if (saved) {
      message = `${saved.name} is in your rankings. ` + (
        summary.showScores
          ? `You scored it ${saved.personal_score.toFixed(2)}.`
          : hiddenScoresText(summary.remaining)
      );
    } else if (!summary) message = 'Your answers are saved.';
    if (!isError && isFirstHike) message += ' Your next hike will be compared with this one.';

    return (
      <Screen edges={SCROLL_EDGES}>
        <NavBar />
        <PageScroll contentContainerStyle={[styles.emptyState, bottomPadding]}>
          <Ionicons
            name={isError ? 'cloud-offline-outline' : 'checkmark-done-circle-outline'}
            size={64}
            color={isError ? Colors.textSecondary : Colors.primary}
          />
          <Text style={styles.emptyTitle} accessibilityRole="header">
            {isError ? 'something went wrong' : saved || !summary ? 'saved' : 'all compared'}
          </Text>
          <Text style={styles.emptySub}>{message}</Text>
          {isError ? (
            <DoneButton label="Try again" onPress={start} />
          ) : (
            <>
              {next ? (
                <DoneButton label="Rank your next hike" onPress={() => router.replace(`/ranking?fixed_id=${next.id}`)} />
              ) : (
                <DoneButton label="Log another hike" onPress={() => router.dismissTo('/explore')} />
              )}
              <TouchableOpacity
                style={styles.quietButton}
                onPress={() => router.dismissTo('/dashboard?view=mylist')}
                accessibilityRole="button"
              >
                <Text style={styles.quietButtonText}>See my rankings</Text>
              </TouchableOpacity>
            </>
          )}
        </PageScroll>
      </Screen>
    );
  }

  if (step === 'bucket') {
    return (
      <Screen edges={SCROLL_EDGES}>
        <NavBar />
        <PageScroll
          contentContainerStyle={[styles.scrollContent, bottomPadding]}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode={DISMISS_KEYBOARD}
          automaticallyAdjustKeyboardInsets
        >
          <View style={styles.header}>
            <Text style={styles.headerWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{isAgain ? 'once more' : isNewReview ? 'another day' : 'initial feeling'}</Text>
            <Text style={styles.headerPart}>noun • <Text style={styles.subheading}>{isAgain ? 'second thoughts' : isNewReview ? 'a new visit' : 'first impression'}</Text></Text>
            <Text style={styles.headerDefinition}>
              {wasJustLogged && (isAgain || isNewReview) ? 'Your hike was added. ' : ''}
              {isAgain
                ? 'How do you feel now about '
                : isNewReview
                  ? 'How was it this time on '
                  : 'How would you broadly categorize your experience on '}
              <Text style={{ fontWeight: '700', color: Colors.text }}>{hike.name}</Text>?
              {isAgain ? ' Pick one to compare it with your other hikes again.' : ''}
              {isNewReview ? " Your score of the trail is the average of your hikes' reviews." : ''}
            </Text>
          </View>

          <View style={styles.commentContainer}>
            <View style={styles.commentHeaderRow}>
              <Text style={styles.commentLabel}>Review</Text>
              {/* The keyboard of a many-lined field has no Done key of its own */}
              {isTyping && (
                <TouchableOpacity style={styles.doneTyping} onPress={Keyboard.dismiss} accessibilityRole="button" accessibilityLabel="Close keyboard">
                  <Text style={styles.copyButtonText}>Done</Text>
                </TouchableOpacity>
              )}
              {hike.strava_notes ? (
                <TouchableOpacity
                  style={styles.copyButton}
                  onPress={() => changeComment(hike.strava_notes)}
                  accessibilityRole="button"
                >
                  <Ionicons name="copy-outline" size={14} color={Colors.primary} />
                  <Text style={styles.copyButtonText}>Copy from Strava</Text>
                </TouchableOpacity>
              ) : null}
            </View>
            <TextInput
              style={[styles.commentInput, { outlineStyle: 'none' } as any, commentFocus.focusStyle]}
              onFocus={() => {
                commentFocus.focusProps.onFocus();
                setIsTyping(true);
              }}
              onBlur={() => {
                commentFocus.focusProps.onBlur();
                setIsTyping(false);
              }}
              maxLength={COMMENT_LIMIT}
              placeholder="Share your thoughts on this trail..."
              placeholderTextColor={Colors.textSecondary}
              accessibilityLabel="Review"
              multiline
              numberOfLines={3}
              value={publicComment}
              onChangeText={changeComment}
            />
            {hike.strava_notes ? (
              <Text style={styles.stravaNotePreview} numberOfLines={2}>
                Strava note: "{hike.strava_notes}"
              </Text>
            ) : null}

            <Text style={[styles.commentLabel, styles.audienceLabel]}>Who can see it</Text>
            <View style={styles.audiences} accessibilityRole="radiogroup" accessibilityLabel="Who can see it">
              {AUDIENCES.map((audience) => {
                const isChosen = audience.isPrivate === isPrivate;
                return (
                  <TouchableOpacity
                    key={audience.label}
                    style={[styles.audience, isChosen && styles.audienceChosen]}
                    onPress={() => setIsPrivate(audience.isPrivate)}
                    accessibilityRole="radio"
                    accessibilityState={{ checked: isChosen }}
                    aria-checked={isChosen}
                  >
                    <Ionicons name={audience.icon} size={18} color={isChosen ? Colors.primary : Colors.textSecondary} />
                    <Text style={[styles.audienceText, isChosen && { color: Colors.text }]}>{audience.label}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>
            <Text style={styles.audienceNote}>
              {!isPrivate
                ? 'Anyone on Ometto can see your score, review and hike, with its map.'
                : user?.isPrivate
                  ? "Only your followers can see it. Your score still counts in the trail's average."
                  : "Only followers you follow back can see it. Your score still counts in the trail's average."}
            </Text>
          </View>

          {olderDraft !== null && (
            <TouchableOpacity
              style={styles.quietButton}
              onPress={() => {
                changeComment(olderDraft);
                setOlderDraft(null);
              }}
              accessibilityRole="button"
              accessibilityHint={olderDraft}
            >
              <Text style={styles.quietButtonText}>This review changed since you last typed here. Use what you typed</Text>
            </TouchableOpacity>
          )}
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
                  {isAgain && hike.bucket?.toLowerCase() === bucket.title && <Text style={styles.bucketNow}>Your rating now</Text>}
                </View>
                <Ionicons name="chevron-forward" size={20} color={Colors.border} />
              </TouchableOpacity>
            ))}
          </View>
          {isAgain && (
            <TouchableOpacity
              style={[styles.quietButton, isSubmitting && styles.disabled]}
              onPress={keepRating}
              disabled={isSubmitting}
              accessibilityRole="button"
            >
              <Text style={styles.quietButtonText}>
                {hasChanges ? 'Keep my rating, save the rest' : 'Keep my rating'}
              </Text>
            </TouchableOpacity>
          )}
        </PageScroll>
      </Screen>
    );
  }

  return (
    <Screen edges={SCROLL_EDGES}>
      <NavBar />
      <PageScroll contentContainerStyle={[styles.scrollContent, bottomPadding]}>
        <View style={styles.header}>
          <Text style={styles.headerWord} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>compare</Text>
          <Text style={styles.headerPart}>verb • <Text style={styles.subheading}>comparing experiences</Text></Text>
          <Text style={styles.headerDefinition}>Which hike did you enjoy more?</Text>
        </View>

        <View style={[styles.pair, isSubmitting && styles.disabled]}>
          <ChoiceCard
            route={hike}
            history={history[hike.id]}
            disabled={isSubmitting}
            onPress={() => vote(hike.id, opponent.id)}
          />
          <ChoiceCard
            route={opponent}
            history={history[opponent.id]}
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
      </PageScroll>
    </Screen>
  );
}

function NavBar() {
  return (
    <View style={styles.navBar}>
      <TouchableOpacity onPress={goBack} style={styles.closeButton} accessibilityRole="button" accessibilityLabel="Close">
        <Ionicons name="close-outline" size={30} color={Colors.text} />
      </TouchableOpacity>
      <OmettoLogo size={24} color={Colors.primary} />
      <View style={styles.closeButton} />
    </View>
  );
}

function DoneButton({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <TouchableOpacity style={styles.doneButton} onPress={onPress} accessibilityRole="button">
      <Text style={styles.doneButtonText}>{label}</Text>
    </TouchableOpacity>
  );
}

interface ChoiceCardProps {
  route: any;
  /** The user's own entry for the trail, for when and how far. */
  history?: any;
  disabled: boolean;
  onPress: () => void;
}

function ChoiceCard({ route, history, disabled, onPress }: ChoiceCardProps) {
  // Their own recorded distance if there is one, else the trail's, said as its page says it
  const distance = history?.distance_meters ? formatMiles(history.distance_meters) : trailDistance(route);
  return (
    <TouchableOpacity
      style={styles.choiceCard}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={['I preferred ' + route.name, route.area, route.is_closed && 'closed now'].filter(Boolean).join(', ')}
    >
      <View style={styles.cardContent}>
        <Text style={styles.trailName} numberOfLines={7}>{route.name}</Text>
        {route.area && <Text style={styles.trailArea} numberOfLines={3}>{route.area}</Text>}
        {route.is_closed && <Text style={styles.metricText}>Closed now</Text>}
        {distance ? (
          <View style={styles.metric}>
            <Ionicons name="resize-outline" size={14} color={Colors.textSecondary} />
            <Text style={styles.metricText}>{distance}</Text>
          </View>
        ) : null}
        {history?.start_date ? (
          <Text style={styles.metricText}>Hiked {new Date(history.start_date).toLocaleDateString()}</Text>
        ) : null}
      </View>
      <View style={styles.selectPrompt}>
        <Text style={styles.promptText}>This one</Text>
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  centered: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: Colors.background },
  navBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: Spacing.screen, paddingVertical: 4 },
  closeButton: { width: 44, height: 44, justifyContent: 'center' },
  scrollContent: { flexGrow: 1, paddingBottom: 40 },
  disabled: { opacity: 0.5 },
  header: { paddingHorizontal: Spacing.screen, marginBottom: Spacing.section },
  headerWord: { fontSize: 40, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  headerPart: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  subheading: { color: Colors.textSecondary, fontStyle: 'normal', fontWeight: '600' },
  headerDefinition: { fontSize: 15, color: Colors.textSecondary, marginTop: 12, lineHeight: 22, fontWeight: '300' },
  pair: { flexGrow: 1, flexDirection: 'row', gap: Spacing.gap, paddingHorizontal: Spacing.screen, minHeight: 280, maxHeight: 460 },
  choiceCard: { flex: 1, minWidth: 0, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, overflow: 'hidden', backgroundColor: Colors.surface },
  trailName: { fontSize: 18, fontWeight: '800', color: Colors.text, textAlign: 'center', marginBottom: 16 },
  trailArea: { fontSize: 13, color: Colors.textSecondary, textAlign: 'center', marginTop: -12, marginBottom: 16 },
  vsOverlay: { ...StyleSheet.absoluteFillObject, justifyContent: 'center', alignItems: 'center' },
  vsBadge: { width: 40, height: 40, borderRadius: 20, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.background, justifyContent: 'center', alignItems: 'center' },
  skipButton: { alignSelf: 'center', padding: 16, marginTop: 16 },
  cardContent: { flex: 1, padding: Spacing.card, justifyContent: 'center', alignItems: 'center' },
  metric: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 6 },
  metricText: { fontSize: 13, color: Colors.textSecondary, fontWeight: '400' },
  selectPrompt: { 
    paddingVertical: 16, 
    borderTopWidth: 1, 
    borderTopColor: Colors.border, 
    alignItems: 'center',
    backgroundColor: Colors.surfaceSecondary
  },
  promptText: { fontSize: 11, fontWeight: '800', color: Colors.primary, textTransform: 'uppercase', letterSpacing: 1 },
  vsText: { fontSize: 11, fontWeight: '900', color: Colors.textSecondary },
  skipText: { fontSize: 14, color: Colors.textSecondary, fontWeight: '300', textDecorationLine: 'underline' },
  emptyState: { flexGrow: 1, justifyContent: 'center', alignItems: 'center', paddingHorizontal: Spacing.screen },
  emptyTitle: { fontSize: 24, fontWeight: '300', color: Colors.text, marginTop: 24, marginBottom: 12 },
  emptySub: { fontSize: 16, color: Colors.textSecondary, textAlign: 'center', lineHeight: 24, fontWeight: '300', marginBottom: Spacing.section },
  doneButton: { backgroundColor: Colors.primary, paddingHorizontal: 32, paddingVertical: 16, borderRadius: Radius.control },
  doneButtonText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '600' },
  quietButton: { minHeight: 44, alignSelf: 'center', justifyContent: 'center', paddingHorizontal: 12, marginTop: Spacing.gap },
  quietButtonText: { color: Colors.primary, fontSize: 16, fontWeight: '600' },
  bucketContainer: { paddingHorizontal: Spacing.screen, gap: Spacing.gap },
  bucketCard: { 
    flexDirection: 'row', 
    alignItems: 'center', 
    backgroundColor: Colors.surface, 
    borderWidth: 1, 
    borderColor: Colors.border, 
    borderRadius: Radius.card,
    padding: Spacing.card, 
    gap: 16 
  },
  bucketIcon: { width: 48, alignItems: 'center' },
  bucketTextContainer: { flex: 1 },
  bucketTitle: { fontSize: 20, fontWeight: '800', color: Colors.text, textTransform: 'lowercase' },
  bucketNow: { fontSize: 12, fontWeight: '700', color: Colors.primary, marginTop: 4 },
  bucketSub: { fontSize: 13, color: Colors.textSecondary, marginTop: 4, fontWeight: '300' },
  commentContainer: { paddingHorizontal: Spacing.screen, marginBottom: 24 },
  commentHeaderRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  doneTyping: { minHeight: 44, minWidth: 44, alignItems: 'flex-end', justifyContent: 'center', marginVertical: -12 },
  commentLabel: { fontSize: 12, fontWeight: '700', color: Colors.textSecondary, textTransform: 'uppercase', letterSpacing: 0.5 },
  commentInput: {
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: Radius.control,
    padding: 12,
    color: Colors.text,
    fontSize: 16, // Below 16px, iOS Safari zooms in on focus
    height: 88,
    textAlignVertical: 'top',
  } as any,
  audienceLabel: { marginTop: 20, marginBottom: 8 },
  audiences: { flexDirection: 'row', gap: 8 },
  audience: {
    flex: 1,
    minHeight: 48,
    paddingHorizontal: 8,
    paddingVertical: 8,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: Radius.control,
  },
  audienceChosen: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  audienceText: { flexShrink: 1, fontSize: 15, fontWeight: '600', color: Colors.textSecondary },
  audienceNote: { fontSize: 13, lineHeight: 18, color: Colors.textSecondary, marginTop: 8 },
  copyButton: { flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 44 },
  copyButtonText: { ...BUTTON_TEXT, color: Colors.primary },
  stravaNotePreview: { fontSize: 11, color: Colors.textSecondary, fontStyle: 'italic', marginTop: 6 },
});
