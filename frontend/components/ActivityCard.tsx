import React from 'react';
import { Pressable, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { timeAgo } from '../lib/date';
import { formatDuration, formatMiles } from '../lib/format';
import { onTrail, RouteProposal, Suggestion } from '../lib/sections';
import { BUTTON_TEXT, Radius, Spacing } from '../constants/Layout';
import { Avatar } from './Avatar';
import { PostPhotos } from './PostPhotos';

interface Props {
  item: any;
  /** Shown in "My Rankings" rather than the social feed. */
  isRankView?: boolean;
  /** An activity that hasn't been matched to a trail yet. */
  isStaging?: boolean;
  /** Place in "My Rankings", once scores show. */
  rank?: number;
  /** Whether the user has ranked enough hikes to see their scores. */
  showScores?: boolean;
  /** Name to show when the item doesn't carry its own. */
  userName?: string;
  onIgnore?: () => void;
  onPromote?: () => void;
  /** Rank the section Ometto suggests for an unmatched activity. */
  onAcceptSuggestion?: () => void;
  isBusy?: boolean;
}

export function ActivityCard({ item, isRankView, isStaging, rank, showScores, userName, onIgnore, onPromote, onAcceptSuggestion, isBusy }: Props) {
  const { user } = useAuth();
  // At large text sizes the score goes under the name, which would otherwise break mid-word beside it
  const isLargeText = useWindowDimensions().fontScale > 1.3;
  const routeId = item.canonical_route_id || item.id;
  const needsRanking = isRankView && !isStaging && !item.is_ranked;
  const showPersonalScore = isRankView && item.is_ranked && showScores;
  const score = isRankView ? (showPersonalScore ? item.personal_score : null) : item.global_rating;
  // In the feed the score is the poster's own, so say whose it is
  const owner = item.user_id === user?.id ? 'your' : `${(item.user_name || 'Explorer').split(' ')[0]}'s`;
  const scoreLabel = isRankView ? (showPersonalScore && item.bucket) || 'rating' : `${owner} score`;
  const distance = item.distance || item.distance_meters;
  // Hikes logged by hand have neither
  // Start to finish where that is known
  const time = item.elapsed_time || item.moving_time;
  const hasMetrics = Boolean(distance || time);
  const proposal: RouteProposal | null = (isStaging && item.proposal) || null;
  const isWaiting = proposal?.status === 'pending';
  const suggestion: Suggestion | null = (isStaging && !isWaiting && item.suggestion) || null;
  const comment = item.public_comment || (isRankView ? item.notes : null);
  // The feed is about someone's hike, and the rankings about the trail
  const open = () => router.push(isRankView ? `/route/${routeId}` : `/hike/${item.id}`);

  return (
    // A tap anywhere opens the hike or trail. Not a button to screen readers or the keyboard, which use the title
    // link, so the card's own buttons are never inside another one
    <Pressable
      style={[styles.activityCard, needsRanking && styles.unrankedCard, isStaging && styles.stagingCard]}
      onPress={isStaging ? undefined : open}
      accessible={false}
      focusable={false}
      tabIndex={-1}
    >
      <View style={[styles.cardHeader, isLargeText && styles.cardHeaderStacked]}>
        <TouchableOpacity
          style={!isLargeText && styles.trailTitleRow}
          onPress={open}
          disabled={isStaging}
          accessibilityRole={isStaging ? undefined : 'link'}
        >
          <Text style={styles.trailNameText} numberOfLines={3}>
            {rank ? <Text style={styles.rankText}>{rank}. </Text> : null}
            {item.trail_name || item.name}
          </Text>
        </TouchableOpacity>
        {!isStaging && (
          <View style={[styles.ratingBadge, isLargeText && styles.ratingBadgeStacked]}>
            <Text style={styles.ratingValueText}>{typeof score === 'number' ? score.toFixed(2) : '--'}</Text>
            <Text style={styles.ratingLabelText} numberOfLines={isLargeText ? undefined : 1}>{scoreLabel}</Text>
          </View>
        )}
      </View>

      <View style={styles.cardMetadata}>
        {/* In the feed, where each card is someone's hike. The name beside it is the link for screen readers */}
        {!isRankView && !isStaging && item.user_id && (
          <Pressable style={styles.avatarLink} onPress={() => router.push(`/user/${item.user_id}`)} hitSlop={6} accessible={false} focusable={false} tabIndex={-1}>
            <Avatar name={item.user_name || 'Explorer'} picture={item.avatar} style={styles.avatar} textStyle={styles.avatarText} />
          </Pressable>
        )}
        <Text
          style={styles.userName}
          numberOfLines={1}
          // In the feed, where each card is someone's hike
          {...(!isRankView && !isStaging && item.user_id
            ? { onPress: () => router.push(`/user/${item.user_id}`), accessibilityRole: 'link' as const, suppressHighlighting: true }
            : {})}
        >
          {item.user_name || userName || 'Explorer'}
        </Text>
        {/* When the review was posted. Lists of one's own trails have none, so the hike's date */}
        <Text style={styles.dateText}>
          {item.reviewed_at
            ? ` • ${timeAgo(item.reviewed_at)}`
            : item.start_date ? ` • ${new Date(item.start_date).toLocaleDateString()}` : ''}
          {item.is_private ? ' • Friends only' : ''}
        </Text>
        {isStaging && (
          <View style={styles.stagingBadge}>
            <Text style={styles.stagingBadgeText}>{isWaiting ? 'Being checked' : 'No trail yet'}</Text>
          </View>
        )}
        {needsRanking && (
          <View style={styles.pendingBadge}>
            <Text style={styles.pendingText}>Needs ranking</Text>
          </View>
        )}
      </View>

      {comment ? <Text style={styles.activityNotes} numberOfLines={2}>"{comment}"</Text> : null}

      {!isStaging && item.photos?.length > 0 && <PostPhotos photos={item.photos} name={item.trail_name || item.name} />}

      {proposal && proposal.status !== 'approved' && (
        <Text style={styles.suggestion}>
          {isWaiting ? 'You named this route ' : "We couldn't add "}
          <Text style={styles.suggestionName}>{proposal.name}</Text>
          {isWaiting ? ". You can rank it once it's approved." : proposal.note ? `: ${proposal.note}` : '.'}
        </Text>
      )}
      {suggestion && (
        <Text style={styles.suggestion}>
          Looks like <Text style={styles.suggestionName}>{suggestion.name}</Text>{onTrail(suggestion)}
        </Text>
      )}

      {(hasMetrics || isStaging || isRankView) && <View style={styles.cardFooter}>
        {hasMetrics && <View style={styles.metricsGroup}>
          {distance ? (
            <View style={styles.footerMetric}>
              <Ionicons name="resize-outline" size={14} color={Colors.textSecondary} />
              <Text style={styles.metricLabel}>{formatMiles(distance)}</Text>
            </View>
          ) : null}
          {time ? (
            <View style={styles.footerMetric}>
              <Ionicons name="timer-outline" size={14} color={Colors.textSecondary} />
              <Text style={styles.metricLabel}>{formatDuration(time)}</Text>
            </View>
          ) : null}
        </View>}

        {isStaging ? (
          <View style={styles.stagingActions}>
            <TouchableOpacity
              style={styles.ignoreAction}
              onPress={onIgnore}
              accessibilityRole="button"
              accessibilityLabel="Hide this activity"
            >
              <Ionicons name="eye-off-outline" size={16} color={Colors.textSecondary} />
            </TouchableOpacity>
            {suggestion ? (
              <>
                <TouchableOpacity
                  style={styles.secondaryAction}
                  onPress={onPromote}
                  accessibilityRole="button"
                  accessibilityLabel={`Change the suggestion for ${item.name}`}
                >
                  <Text style={styles.secondaryActionText}>Change</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.primaryAction, isBusy && { opacity: 0.5 }]}
                  onPress={onAcceptSuggestion}
                  disabled={isBusy}
                  accessibilityRole="button"
                  accessibilityLabel={`Yes, rank ${suggestion.name}`}
                >
                  <Text style={styles.primaryActionText}>Yes, rank it</Text>
                </TouchableOpacity>
              </>
            ) : isWaiting ? (
              <TouchableOpacity
                style={styles.secondaryAction}
                onPress={onPromote}
                accessibilityRole="button"
                accessibilityLabel={`Change ${proposal.name}`}
              >
                <Text style={styles.secondaryActionText}>Change</Text>
              </TouchableOpacity>
            ) : (
              <TouchableOpacity style={styles.primaryAction} onPress={onPromote} accessibilityRole="button" accessibilityLabel="Find the trail">
                <Text style={styles.primaryActionText}>Find the trail</Text>
                <Ionicons name="search" size={12} color={Colors.onPrimary} />
              </TouchableOpacity>
            )}
          </View>
        ) : needsRanking ? (
          <TouchableOpacity
            style={[styles.primaryAction, styles.footerEnd]}
            onPress={() => router.push(`/ranking?fixed_id=${routeId}`)}
            accessibilityRole="button"
            accessibilityLabel="Rank this hike"
          >
            <Text style={styles.primaryActionText}>Rank this hike</Text>
            <Ionicons name="arrow-forward" size={12} color={Colors.onPrimary} />
          </TouchableOpacity>
        ) : isRankView ? (
          <TouchableOpacity
            style={[styles.secondaryAction, styles.footerEnd]}
            onPress={() => router.push(`/ranking?fixed_id=${routeId}&again=1`)}
            accessibilityRole="button"
            accessibilityLabel={`Rerank ${item.name}`}
          >
            <Text style={styles.secondaryActionText}>Rerank</Text>
          </TouchableOpacity>
        ) : null}
      </View>}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  activityCard: {
    marginBottom: Spacing.gap,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: Radius.card,
    padding: Spacing.card,
    backgroundColor: Colors.surface
  },
  unrankedCard: {
    borderColor: Colors.primary,
    backgroundColor: Colors.background,
  },
  cardHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 12 },
  cardHeaderStacked: { flexDirection: 'column', alignItems: 'flex-start' },
  trailTitleRow: { flex: 1, minWidth: 0 },
  rankText: { color: Colors.primary, fontWeight: '800' },
  trailNameText: { fontSize: 20, fontWeight: '300', color: Colors.text, letterSpacing: -0.5 },
  ratingBadge: {
    backgroundColor: Colors.surfaceSecondary,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderWidth: 1,
    borderColor: Colors.primary,
    borderRadius: Radius.control,
    alignItems: 'center',
    maxWidth: 140,
  },
  ratingBadgeStacked: { maxWidth: '100%' },
  ratingValueText: { color: Colors.primary, fontSize: 14, fontWeight: '800' },
  ratingLabelText: { color: Colors.primary, fontSize: 11, fontWeight: '600', textTransform: 'uppercase' },
  cardMetadata: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', rowGap: 6, marginBottom: 12 },
  avatarLink: { marginRight: 8 },
  avatar: { width: 32, height: 32, borderRadius: Radius.control, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: Colors.text, fontSize: 14, fontWeight: '700' },
  userName: { flexShrink: 1, fontSize: 12, color: Colors.primary, fontWeight: '700' },
  dateText: { fontSize: 12, color: Colors.textSecondary, fontWeight: '300' },
  pendingBadge: { marginLeft: 8, backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 6, paddingVertical: 2, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  pendingText: { fontSize: 11, color: Colors.textSecondary, fontWeight: '800', textTransform: 'uppercase' },
  activityNotes: {
    fontSize: 14,
    color: Colors.textSecondary,
    fontStyle: 'italic',
    marginBottom: 16,
    lineHeight: 20,
    fontWeight: '300'
  },
  cardFooter: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 12,
    paddingTop: 12,
    borderTopWidth: 0.5,
    borderTopColor: Colors.border,
  },
  metricsGroup: { flexDirection: 'row', gap: 16 },
  footerMetric: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  metricLabel: { fontSize: 13, color: Colors.textSecondary, fontWeight: '300' },
  // At the right on every card, with or without metrics beside it
  footerEnd: { marginLeft: 'auto' },
  stagingActions: { flexDirection: 'row', alignItems: 'center', gap: 8, marginLeft: 'auto' },
  ignoreAction: { width: 44, height: 44, borderRadius: Radius.control, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
  stagingCard: {
    borderStyle: 'dashed',
    backgroundColor: Colors.surfaceSecondary,
  },
  stagingBadge: { marginLeft: 8, backgroundColor: Colors.primary, paddingHorizontal: 6, paddingVertical: 2, borderRadius: Radius.control },
  stagingBadgeText: { fontSize: 11, color: Colors.onPrimary, fontWeight: '800', textTransform: 'uppercase' },
  suggestion: { fontSize: 15, lineHeight: 22, color: Colors.textSecondary, fontWeight: '300', marginBottom: 16 },
  suggestionName: { color: Colors.text, fontWeight: '600' },
  secondaryAction: { minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', paddingHorizontal: 12, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.background },
  secondaryActionText: { ...BUTTON_TEXT, color: Colors.text },
  primaryAction: { backgroundColor: Colors.primary, paddingHorizontal: 12, minHeight: 44, borderRadius: Radius.control, flexDirection: 'row', alignItems: 'center', gap: 6 },
  primaryActionText: { ...BUTTON_TEXT, color: Colors.onPrimary },
});
