import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { formatDuration, formatMiles } from '../lib/format';
import { onTrail, Suggestion } from '../lib/sections';

interface Props {
  item: any;
  /** Shown in "My Rankings" rather than the social feed. */
  isRankView?: boolean;
  /** An activity that hasn't been matched to a trail yet. */
  isStaging?: boolean;
  /** Whether the user has ranked enough hikes to see their scores. */
  showScores?: boolean;
  /** Name to show when the item doesn't carry its own. */
  userName?: string;
  onIgnore?: () => void;
  onPromote?: () => void;
  /** Rank the section Cairn suggests for an unmatched activity. */
  onAcceptSuggestion?: () => void;
  isBusy?: boolean;
}

export function ActivityCard({ item, isRankView, isStaging, showScores, userName, onIgnore, onPromote, onAcceptSuggestion, isBusy }: Props) {
  const routeId = item.canonical_route_id || item.id;
  const needsRanking = isRankView && !isStaging && !item.is_ranked;
  const showPersonalScore = isRankView && item.is_ranked && showScores;
  const score = isRankView ? (showPersonalScore ? item.personal_score : null) : item.global_rating;
  // Buckets are percentiles, so with only a few hikes ranked they would be misleading
  const scoreLabel = (showPersonalScore && item.bucket) || 'rating';
  const distance = item.distance || item.distance_meters;
  // Hikes logged by hand have neither
  const hasMetrics = Boolean(distance || item.moving_time);
  const suggestion: Suggestion | null = (isStaging && item.suggestion) || null;
  const comment = item.public_comment || (isRankView ? item.notes : null);

  return (
    <View style={[styles.activityCard, needsRanking && styles.unrankedCard, isStaging && styles.stagingCard]}>
      <View style={styles.cardHeader}>
        <TouchableOpacity
          style={styles.trailTitleRow}
          onPress={() => router.push(`/route/${routeId}`)}
          disabled={isStaging}
          accessibilityRole={isStaging ? undefined : 'link'}
        >
          <Text style={styles.trailNameText}>{item.trail_name || item.name}</Text>
        </TouchableOpacity>
        {!isStaging && (
          <View style={styles.ratingBadge}>
            <Text style={styles.ratingValueText}>{typeof score === 'number' ? score.toFixed(2) : '--'}</Text>
            <Text style={styles.ratingLabelText}>{scoreLabel}</Text>
          </View>
        )}
      </View>

      <View style={styles.cardMetadata}>
        <Text style={styles.userName}>{item.user_name || userName || 'Explorer'}</Text>
        <Text style={styles.dotSeparator}> • </Text>
        <Text style={styles.dateText}>
          {item.start_date ? new Date(item.start_date).toLocaleDateString() : 'recent'}
        </Text>
        {(isStaging || needsRanking) && <Text style={styles.dotSeparator}> • </Text>}
        {isStaging && (
          <View style={styles.stagingBadge}>
            <Text style={styles.stagingBadgeText}>Unmatched Activity</Text>
          </View>
        )}
        {needsRanking && (
          <View style={styles.pendingBadge}>
            <Text style={styles.pendingText}>Pending Calibration</Text>
          </View>
        )}
      </View>

      {comment ? <Text style={styles.activityNotes} numberOfLines={2}>"{comment}"</Text> : null}

      {suggestion && (
        <Text style={styles.suggestion}>
          Looks like <Text style={styles.suggestionName}>{suggestion.name}</Text>{onTrail(suggestion)}
        </Text>
      )}

      <View style={styles.cardFooter}>
        {hasMetrics && <View style={styles.metricsGroup}>
          <View style={styles.footerMetric}>
            <Ionicons name="resize-outline" size={14} color={Colors.textSecondary} />
            <Text style={styles.metricLabel}>{formatMiles(distance)}</Text>
          </View>
          <View style={styles.footerMetric}>
            <Ionicons name="timer-outline" size={14} color={Colors.textSecondary} />
            <Text style={styles.metricLabel}>{formatDuration(item.moving_time)}</Text>
          </View>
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
            ) : (
              <TouchableOpacity style={styles.primaryAction} onPress={onPromote} accessibilityRole="button">
                <Text style={styles.primaryActionText}>Promote to Trail</Text>
                <Ionicons name="sparkles" size={12} color="white" />
              </TouchableOpacity>
            )}
          </View>
        ) : needsRanking ? (
          <TouchableOpacity
            style={styles.primaryAction}
            onPress={() => router.push(`/ranking?fixed_id=${routeId}`)}
            accessibilityRole="button"
          >
            <Text style={styles.primaryActionText}>Rank This Hike</Text>
            <Ionicons name="arrow-forward" size={12} color="white" />
          </TouchableOpacity>
        ) : !isRankView ? (
          <View style={styles.socialGroup}>
            <View style={styles.socialItem}>
              <Ionicons name="heart-outline" size={16} color={Colors.textSecondary} />
              <Text style={styles.socialCount}>{item.reactions_count || 0}</Text>
            </View>
            <View style={styles.socialItem}>
              <Ionicons name="chatbubble-outline" size={16} color={Colors.textSecondary} />
              <Text style={styles.socialCount}>{item.comments_count || 0}</Text>
            </View>
          </View>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  activityCard: {
    marginBottom: 20,
    borderWidth: 1,
    borderColor: Colors.border,
    padding: 20,
    backgroundColor: Colors.surface
  },
  unrankedCard: {
    borderColor: Colors.primary,
    backgroundColor: Colors.background,
  },
  cardHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 12 },
  trailTitleRow: { flex: 1, minWidth: 0 },
  trailNameText: { fontSize: 20, fontWeight: '300', color: Colors.text, letterSpacing: -0.5 },
  ratingBadge: {
    backgroundColor: Colors.surfaceSecondary,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderWidth: 1,
    borderColor: Colors.primary,
    alignItems: 'center'
  },
  ratingValueText: { color: Colors.primary, fontSize: 14, fontWeight: '800' },
  ratingLabelText: { color: Colors.primary, fontSize: 10, fontWeight: '600', textTransform: 'uppercase' },
  cardMetadata: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', rowGap: 6, marginBottom: 12 },
  userName: { fontSize: 12, color: Colors.primary, fontWeight: '700' },
  dotSeparator: { fontSize: 12, color: Colors.textSecondary, marginHorizontal: 4 },
  dateText: { fontSize: 12, color: Colors.textSecondary, fontWeight: '300' },
  pendingBadge: { backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 6, paddingVertical: 2, borderWidth: 1, borderColor: Colors.border },
  pendingText: { fontSize: 10, color: Colors.textSecondary, fontWeight: '800', textTransform: 'uppercase' },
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
  socialGroup: { flexDirection: 'row', gap: 12 },
  socialItem: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  socialCount: { fontSize: 12, color: Colors.textSecondary, fontWeight: '500' },
  stagingActions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  ignoreAction: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
  stagingCard: {
    borderStyle: 'dashed',
    backgroundColor: Colors.surfaceSecondary,
  },
  stagingBadge: { backgroundColor: Colors.primary, paddingHorizontal: 6, paddingVertical: 2, borderRadius: 2 },
  stagingBadgeText: { fontSize: 10, color: 'white', fontWeight: '800', textTransform: 'uppercase' },
  suggestion: { fontSize: 15, lineHeight: 22, color: Colors.textSecondary, fontWeight: '300', marginBottom: 16 },
  suggestionName: { color: Colors.text, fontWeight: '600' },
  secondaryAction: { minHeight: 40, justifyContent: 'center', paddingHorizontal: 12, borderWidth: 1, borderColor: Colors.border, backgroundColor: Colors.background },
  secondaryActionText: { color: Colors.text, fontSize: 11, fontWeight: '800', textTransform: 'uppercase' },
  primaryAction: { backgroundColor: Colors.primary, paddingHorizontal: 12, minHeight: 40, flexDirection: 'row', alignItems: 'center', gap: 6 },
  primaryActionText: { color: 'white', fontSize: 11, fontWeight: '800', textTransform: 'uppercase' },
});
