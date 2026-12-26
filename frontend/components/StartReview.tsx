import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { formatMiles } from '../lib/format';
import type { LinePoint } from '../lib/trailMap';
import { LineChoice } from './LineChoice';
import { ReviewField } from './ReviewField';
import { reviewCard } from './reviewCard';
import { SheetButton, sheetStyles } from './Sheet';

/** A place people can set out from, and the trail with the way there added. */
interface Start {
  at: [number, number];
  name: string;
  via: string | null;
  /** What the trail would be called from here. */
  trail_name: string;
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
  // The last option leaves the trail as it is, and goes with no other
  const keep = trail.starts.length;
  const [picked, setPicked] = useState([0]);
  const [shown, setShown] = useState(0);
  const [error, setError] = useState<string | null>(null);
  // Names the admin has typed, by option. An option without one keeps the suggested name
  const [typed, setTyped] = useState<Record<number, string>>({});
  const nameOf = (i: number) => typed[i] ?? trail.starts[i]?.trail_name ?? trail.name;
  const changed = (i: number) => (typed[i] === undefined ? null : typed[i].trim());
  const isTooShort = picked.some((i) => nameOf(i).trim().length < 3);
  // In the order listed: the first one keeps the hikes and ratings
  const starts = [...picked].sort((a, b) => a - b).flatMap((i) => trail.starts[i] ?? []);
  const [first, ...others] = starts;

  const choose = (i: number) => {
    setShown(i);
    setPicked((now) => {
      if (i === keep) return [keep];
      const rest = now.filter((n) => n !== keep);
      if (!rest.includes(i)) return [...rest, i];
      return rest.length > 1 ? rest.filter((n) => n !== i) : rest;
    });
  };

  const save = () =>
    run(async () => {
      setError(null);
      try {
        const path = `/admin/approaches/${trail.route_id}`;
        const names = [...picked].sort((a, b) => a - b).map(changed);
        if (first) await api(`${path}/start`, { method: 'POST', body: { at: first.at, also: others.map((s) => s.at), names } });
        else await api(`${path}/keep`, { method: 'POST', body: { name: changed(keep) } });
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
      <LineChoice label="Where do people set out? Pick all that apply." options={options} chosen={shown} picked={picked} onChoose={choose} disabled={isBusy} />
      {[...picked].sort((a, b) => a - b).map((i) => (
        <ReviewField
          key={i}
          label={picked.length > 1 ? `Trail name from ${trail.starts[i].name}` : 'Trail name'}
          value={nameOf(i)}
          onChange={(name) => setTyped((now) => ({ ...now, [i]: name }))}
          maxLength={100}
        />
      ))}
      {first && others.length > 0 && (
        <Text style={reviewCard.about}>The trail from {first.name} keeps the hikes and ratings. {others.length === 1 ? 'The other becomes a new trail.' : 'The others become new trails.'}</Text>
      )}
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      <SheetButton label={others.length ? `Make ${starts.length} trails` : first ? 'Start the trail here' : 'Keep it as it is'} onPress={save} disabled={isBusy || isTooShort} />
    </View>
  );
}
