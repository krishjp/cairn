import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { formatMiles } from '../lib/format';
import type { LinePoint } from '../lib/trailMap';
import { LineMap } from './LineMap';
import { SheetButton, sheetStyles } from './Sheet';

/** A place people can set out from, and the trail with the way there added. */
interface Start {
  at: [number, number];
  name: string;
  via: string | null;
  way_m: number;
  length_m: number;
  line: LinePoint[];
}

export interface FlaggedTrail {
  route_id: number;
  name: string;
  length_m: number;
  line: LinePoint[];
  /** Nearest first. */
  starts: Start[];
}

/** Asks an admin where an imported trail nobody can start on really begins. */
export function StartReview({ trail, onDone }: { trail: FlaggedTrail; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  // -1 leaves the trail as it is
  const [chosen, setChosen] = useState(trail.starts.length > 0 ? 0 : -1);
  const [error, setError] = useState<string | null>(null);
  const start = trail.starts[chosen];

  const save = () =>
    run(async () => {
      setError(null);
      try {
        const path = `/admin/approaches/${trail.route_id}`;
        if (start) await api(`${path}/start`, { method: 'POST', body: { at: start.at } });
        else await api(`${path}/keep`, { method: 'POST' });
      } catch (e: any) {
        setError(e.message);
        return;
      }
      await onDone();
    });

  const options = [
    ...trail.starts.map((s) => ({
      title: s.name,
      length: s.length_m,
      detail: `adds ${formatMiles(s.way_m)}${s.via ? `, mostly on ${s.via}` : ''}`,
    })),
    { title: 'Keep it as it is', length: trail.length_m, detail: 'a side trail that people reach from another one' },
  ];

  return (
    <View style={styles.card}>
      <Text style={styles.name} accessibilityRole="header">{trail.name}</Text>
      <Text style={styles.about}>No road or parking reaches it, so the first part of the hike may be missing.</Text>
      {/* The map only finds its area once */}
      <LineMap key={chosen} line={start?.line ?? trail.line} />
      <Text style={styles.label}>Where do people set out?</Text>
      <View accessibilityRole="radiogroup" accessibilityLabel="Where do people set out?" style={styles.options}>
        {options.map((option, i) => {
          const value = i < trail.starts.length ? i : -1;
          const isChosen = value === chosen;
          return (
            <TouchableOpacity
              key={value}
              style={[styles.option, isChosen && styles.optionChosen]}
              onPress={() => setChosen(value)}
              disabled={isBusy}
              accessibilityRole="radio"
              accessibilityState={{ checked: isChosen }}
              aria-checked={isChosen}
            >
              <View style={styles.optionText}>
                <Text style={styles.optionTitle}>{option.title}</Text>
                <Text style={styles.optionDetail}>{option.detail}</Text>
              </View>
              <Text style={styles.optionLength}>{formatMiles(option.length)}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <SheetButton label={start ? 'Start the trail here' : 'Keep it as it is'} onPress={save} disabled={isBusy} />
    </View>
  );
}

const styles = StyleSheet.create({
  card: { padding: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.surface },
  name: { fontSize: 20, fontWeight: '600', color: Colors.text, marginBottom: 4 },
  about: { fontSize: 14, lineHeight: 20, color: Colors.textSecondary, marginBottom: 16 },
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 8 },
  options: { gap: 8, marginBottom: 16 },
  option: { minHeight: 56, paddingHorizontal: 12, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', gap: 12, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  optionChosen: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  optionText: { flex: 1, minWidth: 0 },
  optionTitle: { fontSize: 15, fontWeight: '600', color: Colors.text },
  optionDetail: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  optionLength: { fontSize: 15, color: Colors.text },
});
