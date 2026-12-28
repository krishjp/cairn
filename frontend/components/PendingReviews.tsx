/** Reviews saved without a connection: still to send, to choose between, or to rank. */
import { router } from 'expo-router';
import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { BUTTON_TEXT, Radius, Spacing } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useIsOffline } from '../hooks/useIsOffline';
import type { PendingReview } from '../lib/pendingReviews';
import { keepMine, removeReview, useReviews } from '../lib/reviewQueue';

export function PendingReviews() {
  const { user } = useAuth();
  const mine = useReviews().filter((each) => each.userId === user?.id);
  return (
    <>
      {mine.map((review) => (
        <Card key={review.id} review={review} />
      ))}
    </>
  );
}

function Card({ review }: { review: PendingReview }) {
  const isOffline = useIsOffline();
  const trail = review.trailName ?? 'your hike';
  const { sentRouteId, theirs, error } = review;

  let title = `Review of ${trail} waiting to send`;
  let detail = !isOffline && review.activityId ? "If this hike has no trail yet, choose it in My Rankings." : "It's sent once Ometto can be reached.";
  let actions: [string, () => void][] = [['Discard', () => removeReview(review.id)]];
  if (sentRouteId) {
    title = `Review of ${trail} sent`;
    detail = 'Rank it against your other hikes to place it.';
    actions = [
      // The card goes once the questions have loaded, so that a lost signal doesn't lose it
      ['Rank it', () => router.push(`/ranking?fixed_id=${sentRouteId}&activity_id=${review.activityId}&compare=1`)],
      ['Not now', () => removeReview(review.id)],
    ];
  } else if (theirs) {
    title = `Your review of ${trail} changed somewhere else`;
    detail = `Now: ${theirs.at ? `"${theirs.text ?? 'no words'}"` : 'deleted'}\nWritten offline: "${review.comment || 'no words'}"`;
    actions = [
      ['Use the offline one', () => keepMine(review.id)],
      ['Keep what is there', () => removeReview(review.id)],
    ];
  } else if (error) {
    title = `Couldn't send your review of ${trail}`;
    detail = review.comment ? `${error}\n"${review.comment}"` : error;
  }

  return (
    <View style={styles.card}>
      <Text style={styles.title} accessibilityRole="header">{title}</Text>
      <Text style={styles.detail}>{detail}</Text>
      <View style={styles.actions}>
        {actions.map(([label, onPress]) => (
          <TouchableOpacity key={label} style={styles.action} onPress={onPress} accessibilityRole="button">
            <Text style={styles.actionText}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: Colors.surface, borderColor: Colors.primary, borderWidth: 1, borderRadius: Radius.card, padding: Spacing.card, gap: 6, marginBottom: Spacing.gap },
  title: { color: Colors.text, fontSize: 16, fontWeight: '700' },
  detail: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 24 },
  action: { minHeight: 44, justifyContent: 'center' },
  actionText: { ...BUTTON_TEXT, color: Colors.primary },
});
