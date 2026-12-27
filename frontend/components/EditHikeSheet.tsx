import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { toSeconds } from '../lib/format';
import { Calendar, TimeField } from './LogHikeSheet';
import { Sheet, SheetButton, sheetStyles } from './Sheet';

interface Props {
  id: string;
  /** As YYYY-MM-DD, or empty where nothing dated the hike. */
  day: string;
  /** Time spent hiking, if it was said. */
  seconds: number | null;
  onClose: () => void;
  onSaved: () => void;
}

/** Corrects the day and time of a hike. Only what was changed is sent, so what was measured stays. */
export function EditHikeSheet({ id, day, seconds, onClose, onSaved }: Props) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [picked, setPicked] = useState(day);
  const total = seconds ? Math.round(seconds / 60) : 0;
  const [hours, setHours] = useState(total >= 60 ? String(Math.floor(total / 60)) : '');
  const [minutes, setMinutes] = useState(total % 60 ? String(total % 60) : '');
  const [error, setError] = useState<string | null>(null);
  const [opened] = useState({ hours, minutes });

  const save = () =>
    run(async () => {
      setError(null);
      try {
        await api(`/activities/${id}`, {
          method: 'PUT',
          body: {
            ...(picked !== day && { hiked_on: picked }),
            ...((hours !== opened.hours || minutes !== opened.minutes) && { moving_time: toSeconds(hours, minutes) }),
          },
        });
        onSaved();
      } catch (e: any) {
        setError(e.message);
      }
    });

  return (
    <Sheet visible title="Edit hike" onClose={onClose}>
      <Calendar value={picked} onChange={setPicked} />
      <Text style={styles.label}>Time hiking (optional)</Text>
      <View style={styles.time}>
        <TimeField unit="hr" label="Hours hiking" value={hours} onChange={setHours} />
        <TimeField unit="min" label="Minutes hiking" value={minutes} onChange={setMinutes} />
      </View>
      {error && <Text style={sheetStyles.error}>{error}</Text>}
      <SheetButton label="Save" onPress={save} disabled={isBusy} />
    </Sheet>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 14, color: Colors.textSecondary, marginBottom: 8 },
  time: { flexDirection: 'row', gap: 8, marginBottom: 16 },
});
