import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { Colors } from '../constants/Colors';
import { bikeIn, trailDistance, type TrailSummary } from '../lib/sections';

/**
 * "3.4 mi one way • part of John Muir Trail", so a section isn't mistaken for the whole trail.
 * After a search for a place along it, "passes Top of the World".
 * Under it the park and state, which tell trails with the same name apart.
 */
export function TrailFacts({ trail }: { trail: TrailSummary }) {
  const count = trail.section_count ?? 0;
  const facts = [
    trail.is_closed ? 'Closed now' : null,
    trailDistance(trail),
    bikeIn(trail),
    trail.matched_place ? `passes ${trail.matched_place}` : null,
    trail.parent ? `part of ${trail.parent.name}` : null,
    count > 0 ? `${count} ${count === 1 ? 'section' : 'sections'}` : null,
  ].filter(Boolean);
  const place = [trail.area, trail.region].filter(Boolean).join(', ');
  return (
    <>
      {facts.length > 0 && <Text style={styles.facts}>{facts.join(' • ')}</Text>}
      {!!place && <Text style={styles.facts}>{place}</Text>}
    </>
  );
}

const styles = StyleSheet.create({
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
});
