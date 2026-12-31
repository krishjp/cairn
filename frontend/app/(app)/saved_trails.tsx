import React, { useCallback, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { router, useFocusEffect } from 'expo-router';
import { ImportRoute } from '../../components/ImportRoute';
import { PeopleHeader, peopleStyles } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { Radius } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { listSaved, SavedTrail } from '../../lib/offline/saved';
import { DEVICE } from '../../lib/device';

/** The trails kept on this phone, which open without a connection. */
export default function SavedTrailsScreen() {
  usePageTitle('Saved trails');
  const [trails, setTrails] = useState<SavedTrail[]>([]);
  useFocusEffect(useCallback(() => setTrails(listSaved()), []));

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="saved trails" definition={`kept on this ${DEVICE}`} />
      <PageScroll contentContainerStyle={peopleStyles.scrollContent}>
        <ImportRoute />
        {trails.map((saved) => (
          <TouchableOpacity key={saved.id} style={styles.row} onPress={() => router.push(`/route/${saved.id}`)} accessibilityRole="link">
            <Text style={styles.name}>{saved.trail.name}</Text>
            <Text style={styles.date}>{new Date(saved.savedAt).toLocaleDateString()}</Text>
          </TouchableOpacity>
        ))}
        {trails.length === 0 && <Text style={peopleStyles.emptyText}>Open a trail and choose "Save for offline", or import a route.</Text>}
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 12, marginBottom: 8, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  name: { flex: 1, color: Colors.text, fontSize: 16 },
  date: { color: Colors.textSecondary, fontSize: 13 },
});
