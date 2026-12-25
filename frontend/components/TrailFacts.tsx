import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { Colors } from '../constants/Colors';
import { formatMiles } from '../lib/format';
import type { TrailSummary } from '../lib/sections';

/** "3.4 mi • part of John Muir Trail", so a section isn't mistaken for the whole trail. */
export function TrailFacts({ trail }: { trail: TrailSummary }) {
  const count = trail.section_count ?? 0;
  const facts = [
    trail.length_m ? `${formatMiles(trail.length_m)}${trail.is_one_way ? ' one way' : ''}` : null,
    trail.parent ? `part of ${trail.parent.name}` : null,
    count > 0 ? `${count} ${count === 1 ? 'section' : 'sections'}` : null,
  ].filter(Boolean);
  return facts.length > 0 ? <Text style={styles.facts}>{facts.join(' • ')}</Text> : null;
}

const styles = StyleSheet.create({
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
});
