import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { formatMiles } from '../lib/format';
import type { LinePoint } from '../lib/trailMap';
import { LineChoice } from './LineChoice';
import { reviewCard } from './reviewCard';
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
  // The last option leaves the trail as it is
  const [chosen, setChosen] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const start: Start | undefined = trail.starts[chosen];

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
      ...s,
      title: s.name,
      detail: `adds ${formatMiles(s.way_m)}${s.via ? `, mostly on ${s.via}` : ''}`,
    })),
    { ...trail, title: 'Keep it as it is', detail: 'a side trail that people reach from another one' },
  ];

  return (
    <View style={reviewCard.card}>
      <Text style={reviewCard.name} accessibilityRole="header">{trail.name}</Text>
      <Text style={reviewCard.about}>No road or parking reaches it, so the first part of the hike may be missing. Lengths are one way.</Text>
      <LineChoice label="Where do people set out?" options={options} chosen={chosen} onChoose={setChosen} disabled={isBusy} />
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <SheetButton label={start ? 'Start the trail here' : 'Keep it as it is'} onPress={save} disabled={isBusy} />
    </View>
  );
}
