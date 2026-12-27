import React, { useCallback, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { router, useFocusEffect } from 'expo-router';
import { PeopleHeader, peopleStyles } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { Radius } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { usePageTitle } from '../../hooks/usePageTitle';
import { pageFacts, TrailSummary } from '../../lib/sections';

type Trail = TrailSummary & {
  rating: number | null;
  location: string | null;
  about: string | null;
  saved_at: string;
};

/** The trails bookmarked to hike. */
export default function WantToHikeScreen() {
  usePageTitle('Want to hike');
  const { api } = useAuth();
  const [trails, setTrails] = useState<Trail[] | null>(null);
  const [hasFailed, setHasFailed] = useState(false);

  // Also on the way back from a trail, which may have been taken off the list
  useFocusEffect(useCallback(() => {
    api<Trail[]>('/routes/bookmarks')
      .then((data) => {
        setTrails(data);
        setHasFailed(false);
      })
      .catch(() => setHasFailed(true));
  }, [api]));

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="want to hike" definition="trails on your list" />
      <PageScroll contentContainerStyle={peopleStyles.scrollContent}>
        {trails?.map((trail) => (
          <TouchableOpacity key={trail.id} style={styles.row} onPress={() => router.push(`/route/${trail.id}`)} accessibilityRole="link">
            <View style={styles.about}>
              <Text style={styles.name}>{trail.name}</Text>
              {trail.location && <Text style={styles.detail}>{trail.location}</Text>}
              {pageFacts(trail).length > 0 && <Text style={styles.facts}>{pageFacts(trail).join(' • ')}</Text>}
              {trail.about && <Text style={styles.detail} numberOfLines={2}>{trail.about}</Text>}
              <Text style={styles.detail}>Saved {new Date(trail.saved_at).toLocaleDateString()}</Text>
            </View>
            {trail.rating !== null && <Text style={styles.rating}>{trail.rating.toFixed(2)}</Text>}
          </TouchableOpacity>
        ))}
        {hasFailed && !trails && <Text style={peopleStyles.emptyText}>Couldn't load your list. Please try again.</Text>}
        {trails?.length === 0 && <Text style={peopleStyles.emptyText}>Tap the bookmark on a trail to keep it here.</Text>}
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: 12, padding: 12, marginBottom: 8, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  about: { flex: 1, gap: 2 },
  name: { color: Colors.text, fontSize: 16 },
  detail: { color: Colors.textSecondary, fontSize: 13 },
  facts: { color: Colors.primary, fontSize: 13 },
  rating: { color: Colors.textSecondary, fontSize: 13 },
});
