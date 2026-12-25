import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { formatMiles } from '../lib/format';
import type { LinePoint } from '../lib/trailMap';
import { LineChoice } from './LineChoice';
import { LineMap } from './LineMap';
import { reviewCard } from './reviewCard';
import { ReviewField } from './ReviewField';
import { SheetButton, sheetStyles } from './Sheet';

export interface OfficialTrail {
  id: number;
  name: string;
  /** The agency that mapped it. */
  source: string;
  length_m: number;
  line: LinePoint[];
  /** The trail we have, or null if it is missing. */
  ours: { name: string; length_m: number; line: LinePoint[] } | null;
}

/** Asks an admin which line of a trail is right, or whether to add one we don't have. */
export function OfficialReview({ trail, onDone }: { trail: OfficialTrail; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [chosen, setChosen] = useState(0);
  const [name, setName] = useState(trail.name);
  const [error, setError] = useState<string | null>(null);
  const { ours } = trail;

  const send = (action: 'use' | 'skip', body?: object) =>
    run(async () => {
      setError(null);
      try {
        await api(`/admin/official/${trail.id}/${action}`, { method: 'POST', body });
      } catch (e: any) {
        setError(e.message);
        return;
      }
      await onDone();
    });
  const alert = error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>;

  if (ours) {
    const options = [
      { ...ours, title: 'Ours', detail: 'from OpenStreetMap' },
      { ...trail, title: 'Official', detail: `from ${trail.source}` },
    ];
    return (
      <View style={reviewCard.card}>
        <Text style={reviewCard.name} accessibilityRole="header">{ours.name}</Text>
        <Text style={reviewCard.about}>The official map shows this trail differently. Lengths are one way.</Text>
        <LineChoice label="Which one is right?" options={options} chosen={chosen} onChoose={setChosen} disabled={isBusy} />
        {alert}
        <SheetButton label={chosen === 0 ? 'Keep ours' : 'Use the official one'} onPress={() => send(chosen === 0 ? 'skip' : 'use')} disabled={isBusy} />
      </View>
    );
  }
  return (
    <View style={reviewCard.card}>
      <Text style={reviewCard.name} accessibilityRole="header">{trail.name}</Text>
      <Text style={reviewCard.about}>
        We don&apos;t have this trail. {formatMiles(trail.length_m)} one way, from {trail.source}.
      </Text>
      <LineMap line={trail.line} />
      <ReviewField label="Name everyone will see" value={name} onChange={setName} maxLength={100} />
      {alert}
      <SheetButton label="Add this trail" onPress={() => send('use', { name: name.trim() })} disabled={isBusy || name.trim().length < 3} />
      <SheetButton quiet label="Leave it out" onPress={() => send('skip')} disabled={isBusy} />
    </View>
  );
}
