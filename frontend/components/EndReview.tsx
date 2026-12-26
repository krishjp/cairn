import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import type { LinePoint } from '../lib/trailMap';
import { LineChoice } from './LineChoice';
import { ReviewField } from './ReviewField';
import { reviewCard } from './reviewCard';
import { SheetButton, sheetStyles } from './Sheet';

/** An end of the trail people can set out from, and the trail from there to the place. */
interface Start {
  at: [number, number];
  name: string | null;
  length_m: number;
  line: LinePoint[];
}

export interface LongTrail {
  route_id: number;
  name: string;
  /** The peak or lake it is named after. */
  place: string;
  length_m: number;
  line: LinePoint[];
  starts: Start[];
}

/** Asks an admin whether a trail ends at the place it is named after, or goes on. */
export function EndReview({ trail, onDone }: { trail: LongTrail; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  // The last option leaves the trail as it is
  const [chosen, setChosen] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const start: Start | undefined = trail.starts[chosen];
  const [name, setName] = useState(trail.name);

  const save = () =>
    run(async () => {
      setError(null);
      try {
        const path = `/admin/ends/${trail.route_id}`;
        const renamed = name.trim() === trail.name ? null : name.trim();
        if (start) await api(`${path}/end`, { method: 'POST', body: { at: start.at, name: renamed } });
        else await api(`${path}/keep`, { method: 'POST', body: { name: renamed } });
      } catch (e: any) {
        setError(e.message);
        return;
      }
      await onDone();
    });

  const options = [
    ...trail.starts.map((s, i) => ({
      ...s,
      title: `End at ${trail.place}`,
      detail: `from ${s.name ?? (i === 0 ? 'the end people can reach' : 'the other end')}`,
    })),
    { ...trail, title: 'Keep all of it', detail: 'people hike it to the end' },
  ];

  return (
    <View style={reviewCard.card}>
      <Text style={reviewCard.name} accessibilityRole="header">{trail.name}</Text>
      <Text style={reviewCard.about}>
        On OpenStreetMap it goes on past {trail.place}, so it may be longer than the hike people mean. Lengths are one way.
      </Text>
      <LineChoice label="Where does the hike end?" options={options} chosen={chosen} onChoose={setChosen} disabled={isBusy} />
      <ReviewField label="Trail name" value={name} onChange={setName} maxLength={100} />
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <SheetButton label={start ? 'End the trail here' : 'Keep all of it'} onPress={save} disabled={isBusy || name.trim().length < 3} />
    </View>
  );
}
