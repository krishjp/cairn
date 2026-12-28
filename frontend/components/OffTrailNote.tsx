import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { confirm, notify } from '../lib/dialogs';
import type { OffTrail } from '../lib/sections';
import { MatchSheet } from './MatchSheet';
import { SheetButton } from './Sheet';

interface Props {
  hike: OffTrail;
  /** The hiker answered. Gets the trail the hike is on now, or null for none, unless they picked another one. */
  onSettled: (routeId?: number | null) => void;
}

/** Says that a ranked hike was trimmed off its trail, and asks its hiker what to do about it. */
export function OffTrailNote({ hike, onSettled }: Props) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [isPicking, setIsPicking] = useState(false);
  const { trail, activity_id: id, is_one_of_several: isOneOfSeveral } = hike;

  const answer = (choice: 'keep' | 'unrank') =>
    run(async () => {
      if (choice === 'unrank') {
        const after = isOneOfSeveral ? 'The hike stays on this trail, not ranked.' : 'The hike stays, and Ometto looks for its trail again.';
        const message = `Your score and review of ${trail.name} will be deleted. This can't be undone. ${after}`;
        if (!(await confirm('Delete your ranking?', message, 'Delete'))) return;
      }
      try {
        const { route_id } = await api<{ route_id: number | null }>(`/activities/${id}/off-trail`, { method: 'POST', body: { answer: choice } });
        onSettled(route_id);
      } catch (e: any) {
        notify("Couldn't save that", e.message);
      }
    });

  return (
    <View style={styles.box}>
      <Text style={styles.text} accessibilityRole="alert">
        The trimmed track doesn't cover all of <Text style={styles.name}>{trail.name}</Text> any more. The hike is still on that trail, because you ranked it.
      </Text>
      <Text style={styles.sub}>If you pick another trail, your ranking of this one only shows while another hike of yours is on it.</Text>
      <SheetButton label="Keep it on this trail" onPress={() => answer('keep')} disabled={isBusy} />
      <SheetButton quiet label="Pick another trail" onPress={() => setIsPicking(true)} disabled={isBusy} />
      <SheetButton quiet label="Delete my ranking" onPress={() => answer('unrank')} disabled={isBusy} />
      <MatchSheet
        activity={isPicking ? { id, name: trail.name, isSearchOnly: isOneOfSeveral } : null}
        onClose={() => setIsPicking(false)}
        onMatched={() => onSettled()}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderWidth: 1, borderColor: Colors.primary, borderRadius: Radius.control, padding: 12 },
  text: { color: Colors.text, fontSize: 14, lineHeight: 20 },
  name: { fontWeight: '600' },
  sub: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20, marginTop: 4, marginBottom: 8 },
});
