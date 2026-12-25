import React, { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useReloadWhenBack } from '../hooks/useReloadWhenBack';
import { HikedTrail, hikedLength } from '../lib/sections';
import { LoadError } from './LoadError';
import { SheetButton, sheetStyles } from './Sheet';

interface Props {
  activityId: string;
  disabled: boolean;
  onChoose: (trailIds: number[]) => void;
  /** Says whether any trails were found, once that is known. */
  onLoaded: (hasTrails: boolean) => void;
}

/** The trails a recorded hike went along, to pick one or more to rank. */
export function HikedTrails({ activityId, disabled, onChoose, onLoaded }: Props) {
  const { api } = useAuth();
  const [trails, setTrails] = useState<HikedTrail[] | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [hasError, setHasError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let isCurrent = true;
    setHasError(false);
    api<HikedTrail[]>(`/activities/${activityId}/trails`)
      .then((found) => {
        if (!isCurrent) return;
        setTrails(found);
        if (found.length === 1) setPicked([found[0].trail.id]);
        onLoaded(found.length > 0);
      })
      .catch(() => isCurrent && setHasError(true));
    return () => {
      isCurrent = false;
    };
  }, [api, activityId, attempt]);
  useReloadWhenBack(hasError, () => setAttempt((n) => n + 1));

  if (hasError) return <LoadError message="Couldn't check which trails you were on." onRetry={() => setAttempt((n) => n + 1)} />;
  if (!trails) return <ActivityIndicator color={Colors.primary} style={styles.loading} accessibilityLabel="Looking for trails" />;
  if (trails.length === 0) return null;

  const toggle = (id: number) => setPicked((ids) => (ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]));

  return (
    <View style={styles.box}>
      <Text style={sheetStyles.sub}>Your hike went along these. Pick the ones you want to rank:</Text>
      {trails.map((hiked) => {
        const isPicked = picked.includes(hiked.trail.id);
        return (
          <TouchableOpacity
            key={hiked.trail.id}
            style={styles.row}
            onPress={() => toggle(hiked.trail.id)}
            disabled={disabled}
            accessibilityRole="checkbox"
            aria-checked={isPicked}
            accessibilityLabel={`${hiked.trail.name}, ${hikedLength(hiked)}`}
          >
            <Ionicons
              name={isPicked ? 'checkbox' : 'square-outline'}
              size={24}
              color={isPicked ? Colors.primary : Colors.textSecondary}
            />
            <View style={styles.text}>
              <Text style={styles.name}>{hiked.trail.name}</Text>
              <Text style={styles.facts}>{hikedLength(hiked)}</Text>
            </View>
          </TouchableOpacity>
        );
      })}
      <View style={styles.action}>
        <SheetButton
          label={picked.length > 1 ? `Rank these ${picked.length} trails` : 'Rank this trail'}
          onPress={() => onChoose(picked)}
          disabled={disabled || picked.length === 0}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  loading: { marginVertical: 20 },
  box: { marginBottom: Spacing.gap },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: Colors.border },
  text: { flex: 1, minWidth: 0 },
  name: { fontSize: 16, color: Colors.text },
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  action: { marginTop: 16 },
});
