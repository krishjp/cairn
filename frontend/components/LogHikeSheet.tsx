import React, { useEffect, useRef, useState } from 'react';
import { Modal, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { daysAgo, monthGrid } from '../lib/date';

const WEEKDAYS = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

interface Props {
  /** The trail to log, or null while the sheet is closed. */
  trail: { id: number; name: string } | null;
  onClose: () => void;
}

/** "I hiked this": pick a day, then go straight to ranking the hike. */
export function LogHikeSheet({ trail, onClose }: Props) {
  const { api } = useAuth();
  const [day, setDay] = useState(daysAgo(0));
  const [showCalendar, setShowCalendar] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const saving = useRef(false);

  useEffect(() => {
    if (!trail) return;
    setDay(daysAgo(0));
    setShowCalendar(false);
    setError(null);
  }, [trail]);

  const save = async () => {
    if (!trail || saving.current) return;
    saving.current = true;
    setIsSaving(true);
    setError(null);
    try {
      await api('/activities/manual', { method: 'POST', body: { route_id: trail.id, hiked_on: day } });
      onClose();
      router.push(`/ranking?fixed_id=${trail.id}`);
    } catch (e: any) {
      setError(e.message);
    } finally {
      saving.current = false;
      setIsSaving(false);
    }
  };

  const choices = [
    { label: 'Today', isSelected: !showCalendar && day === daysAgo(0), onPress: () => { setDay(daysAgo(0)); setShowCalendar(false); } },
    { label: 'Yesterday', isSelected: !showCalendar && day === daysAgo(1), onPress: () => { setDay(daysAgo(1)); setShowCalendar(false); } },
    { label: 'Earlier', isSelected: showCalendar, onPress: () => setShowCalendar(true) },
  ];

  return (
    <Modal visible={trail !== null} animationType="fade" transparent onRequestClose={onClose}>
      <View style={styles.overlay}>
        <View style={styles.sheet}>
          <View style={styles.titleRow}>
            <Text style={styles.title} accessibilityRole="header">I hiked this</Text>
            <TouchableOpacity onPress={onClose} style={styles.close} accessibilityRole="button" accessibilityLabel="Close">
              <Ionicons name="close" size={24} color={Colors.text} />
            </TouchableOpacity>
          </View>
          <ScrollView keyboardShouldPersistTaps="handled">
            <Text style={styles.trailName}>{trail?.name}</Text>
            <View style={styles.choices}>
              {choices.map((choice) => (
                <TouchableOpacity
                  key={choice.label}
                  style={[styles.choice, choice.isSelected && styles.choiceSelected]}
                  onPress={choice.onPress}
                  accessibilityRole="button"
                  aria-selected={choice.isSelected}
                >
                  <Text style={[styles.choiceText, choice.isSelected && styles.choiceTextSelected]}>{choice.label}</Text>
                </TouchableOpacity>
              ))}
            </View>
            {showCalendar && <Calendar value={day} onChange={setDay} />}
            {error && <Text style={styles.error}>{error}</Text>}
            <TouchableOpacity
              style={[styles.save, isSaving && { opacity: 0.5 }]}
              onPress={save}
              disabled={isSaving}
              accessibilityRole="button"
            >
              <Text style={styles.saveText}>Log and rank</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

function Calendar({ value, onChange }: { value: string; onChange: (day: string) => void }) {
  const today = daysAgo(0);
  const [year, monthNumber] = value.split('-').map(Number);
  const [month, setMonth] = useState(new Date(year, monthNumber - 1, 1));
  const move = (months: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + months, 1));
  const now = new Date();
  const isThisMonth = month.getFullYear() === now.getFullYear() && month.getMonth() === now.getMonth();

  return (
    <View style={styles.calendar}>
      <View style={styles.monthRow}>
        <MonthButton icon="play-back" label="Previous year" onPress={() => move(-12)} />
        <MonthButton icon="chevron-back" label="Previous month" onPress={() => move(-1)} />
        <Text style={styles.monthName}>
          {month.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}
        </Text>
        <MonthButton icon="chevron-forward" label="Next month" onPress={() => move(1)} disabled={isThisMonth} />
      </View>
      <View style={styles.week}>
        {WEEKDAYS.map((weekday, i) => (
          <Text key={i} style={styles.weekday} aria-hidden>{weekday}</Text>
        ))}
      </View>
      {monthGrid(month.getFullYear(), month.getMonth()).map((week, row) => (
        <View key={row} style={styles.week}>
          {week.map((day, column) =>
            day ? (
              <TouchableOpacity
                key={day}
                style={[styles.day, day === value && styles.daySelected]}
                onPress={() => onChange(day)}
                disabled={day > today}
                accessibilityRole="button"
                accessibilityLabel={new Date(`${day}T00:00:00`).toLocaleDateString()}
                aria-selected={day === value}
              >
                <Text style={[styles.dayText, day > today && styles.dayTextOff, day === value && styles.dayTextSelected]}>
                  {Number(day.slice(8))}
                </Text>
              </TouchableOpacity>
            ) : (
              <View key={column} style={styles.day} />
            )
          )}
        </View>
      ))}
    </View>
  );
}

interface MonthButtonProps {
  icon: React.ComponentProps<typeof Ionicons>['name'];
  label: string;
  onPress: () => void;
  disabled?: boolean;
}

function MonthButton({ icon, label, onPress, disabled }: MonthButtonProps) {
  return (
    <TouchableOpacity
      onPress={onPress}
      disabled={disabled}
      style={styles.monthButton}
      accessibilityRole="button"
      accessibilityLabel={label}
    >
      <Ionicons name={icon} size={18} color={disabled ? Colors.border : Colors.text} />
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.8)', justifyContent: 'center', alignItems: 'center', padding: 20 },
  sheet: { backgroundColor: Colors.background, width: '100%', maxWidth: 400, maxHeight: '100%', padding: 24, borderWidth: 1, borderColor: Colors.border },
  titleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 28, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  close: { width: 44, height: 44, alignItems: 'flex-end', justifyContent: 'center' },
  trailName: { fontSize: 14, color: Colors.textSecondary, fontStyle: 'italic', marginBottom: 20 },
  choices: { flexDirection: 'row', gap: 8, marginBottom: 16 },
  choice: { flex: 1, minHeight: 44, justifyContent: 'center', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  choiceSelected: { borderColor: Colors.primary },
  choiceText: { fontSize: 14, color: Colors.textSecondary },
  choiceTextSelected: { color: Colors.text, fontWeight: '700' },
  calendar: { marginBottom: 16 },
  monthRow: { flexDirection: 'row', alignItems: 'center' },
  monthButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  monthName: { flex: 1, textAlign: 'center', color: Colors.text, fontSize: 15 },
  week: { flexDirection: 'row' },
  weekday: { flex: 1, textAlign: 'center', color: Colors.textSecondary, fontSize: 11, paddingVertical: 4 },
  day: { flex: 1, height: 40, alignItems: 'center', justifyContent: 'center' },
  daySelected: { backgroundColor: Colors.primary },
  dayText: { color: Colors.text, fontSize: 15 },
  dayTextOff: { color: Colors.border },
  dayTextSelected: { color: 'white', fontWeight: '700' },
  error: { color: Colors.error, fontSize: 14, marginBottom: 16 },
  save: { backgroundColor: Colors.primary, minHeight: 48, alignItems: 'center', justifyContent: 'center' },
  saveText: { color: 'white', fontSize: 16, fontWeight: '600' },
});
