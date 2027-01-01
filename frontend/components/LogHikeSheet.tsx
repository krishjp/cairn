import React, { useState } from 'react';
import { InputAccessoryView, Keyboard, Platform, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { useFocusBorder } from '../hooks/useFocusBorder';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { usePartRoute } from '../hooks/usePartRoute';
import { daysAgo, monthGrid } from '../lib/date';
import { toSeconds } from '../lib/format';
import { hasParts, Part, trailDistance, TrailSummary, withArticle } from '../lib/sections';
import { PartPicker } from './PartPicker';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { Radius } from '../constants/Layout';

const WEEKDAYS = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

interface Props {
  /** The trail to log, or null while the sheet is closed. */
  trail: TrailSummary | null;
  onClose: () => void;
}

/** "I hiked this": say which part if the trail is a long one, pick a day and maybe a time, then go straight to ranking the hike. */
export function LogHikeSheet({ trail, onClose }: Props) {
  // Mounted per trail, so every opening starts from the first step
  return trail && <LogHike key={trail.id} trail={trail} onClose={onClose} />;
}

function LogHike({ trail, onClose }: { trail: TrailSummary; onClose: () => void }) {
  const { api } = useAuth();
  const getPartRoute = usePartRoute();
  const { isBusy, run } = useOneAtATime();
  const asksPart = hasParts(trail);
  const [step, setStep] = useState<'list' | 'range' | 'day'>(asksPart ? 'list' : 'day');
  const [part, setPart] = useState<Part>(trail);
  const [day, setDay] = useState(daysAgo(0));
  const [showCalendar, setShowCalendar] = useState(false);
  const [hours, setHours] = useState('');
  const [minutes, setMinutes] = useState('');
  const [error, setError] = useState<string | null>(null);

  const save = () =>
    run(async () => {
      setError(null);
      try {
        const routeId = await getPartRoute(trail.id, part);
        const { activity } = await api<{ activity: { id: string } }>('/activities/manual', {
          method: 'POST',
          body: { route_id: routeId, hiked_on: day, moving_time: toSeconds(hours, minutes) },
        });
        onClose();
        router.push(`/ranking?fixed_id=${routeId}&activity_id=${activity.id}&logged=1`);
      } catch (e: any) {
        setError(e.message);
      }
    });

  if (step !== 'day') {
    return (
      <Sheet visible title="Which part?" onClose={onClose} onBack={step === 'range' ? () => setStep('list') : undefined}>
        <PartPicker
          trail={trail}
          view={step}
          initial={'id' in part ? undefined : part}
          onChooseRange={() => setStep('range')}
          onPick={(picked) => {
            setPart(picked);
            setError(null);
            setStep('day');
          }}
        />
      </Sheet>
    );
  }

  const choices = [
    { label: 'Today', isSelected: !showCalendar && day === daysAgo(0), onPress: () => { setDay(daysAgo(0)); setShowCalendar(false); } },
    { label: 'Yesterday', isSelected: !showCalendar && day === daysAgo(1), onPress: () => { setDay(daysAgo(1)); setShowCalendar(false); } },
    { label: 'Earlier', isSelected: showCalendar, onPress: () => setShowCalendar(true) },
  ];
  const isWhole = 'id' in part && part.id === trail.id;
  // A section opened from its own page belongs to its parent; one picked here belongs to this trail
  const fullTrail = isWhole ? trail.parent?.name : trail.name;
  // As the trail's own page says it. A stretch nobody has made a section of yet ends elsewhere than it starts
  const distance = trailDistance(
    isWhole
      ? { length_m: part.length_m, is_one_way: trail.is_one_way, loop_m: trail.loop_m, is_open_loop: trail.is_open_loop, parent: trail.parent }
      : { length_m: part.length_m, is_one_way: part.is_one_way ?? true, parent: trail }
  );

  return (
    <Sheet visible title="I hiked this" onClose={onClose} onBack={asksPart ? () => setStep('id' in part ? 'list' : 'range') : undefined}>
      <Text style={styles.trailName}>{part.name}</Text>
      <Text style={sheetStyles.sub}>
        {[distance, fullTrail && `part of ${withArticle(fullTrail)}`].filter(Boolean).join(' • ')}
      </Text>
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
      <Text style={styles.timeLabel}>Time hiking (optional)</Text>
      <View style={styles.time}>
        <TimeField unit="hr" label="Hours hiking" value={hours} onChange={setHours} />
        <TimeField unit="min" label="Minutes hiking" value={minutes} onChange={setMinutes} />
      </View>
      {error && <Text style={sheetStyles.error}>{error}</Text>}
      <SheetButton label="Log and rank" onPress={save} disabled={isBusy} />
    </Sheet>
  );
}

interface TimeFieldProps {
  unit: string;
  label: string;
  value: string;
  onChange: (digits: string) => void;
}

export function TimeField({ unit, label, value, onChange }: TimeFieldProps) {
  const { focusStyle, focusProps } = useFocusBorder();
  return (
    <View style={[styles.timeField, focusStyle]}>
      <TextInput
        style={[styles.timeInput, { outlineStyle: 'none' } as any]}
        value={value}
        onChangeText={(text) => onChange(text.replace(/\D/g, ''))}
        {...focusProps}
        placeholder="0"
        placeholderTextColor={Colors.textSecondary}
        keyboardType="number-pad"
        maxLength={3}
        selectTextOnFocus
        selectionColor={Colors.primary}
        accessibilityLabel={label}
        inputAccessoryViewID={Platform.OS === 'ios' ? `done-${unit}` : undefined}
      />
      <Text style={styles.timeUnit} aria-hidden>{unit}</Text>
      {/* A number pad has no key that puts it away */}
      {Platform.OS === 'ios' && (
        <InputAccessoryView nativeID={`done-${unit}`}>
          <View style={styles.accessory}>
            <TouchableOpacity style={styles.done} onPress={Keyboard.dismiss} accessibilityRole="button">
              <Text style={styles.doneText}>Done</Text>
            </TouchableOpacity>
          </View>
        </InputAccessoryView>
      )}
    </View>
  );
}

export function Calendar({ value, onChange }: { value: string; onChange: (day: string) => void }) {
  const today = daysAgo(0);
  // No day yet opens on this month, with none picked
  const [year, monthNumber] = (value || today).split('-').map(Number);
  const [month, setMonth] = useState(new Date(year, monthNumber - 1, 1));
  const now = new Date();
  const thisMonth = new Date(now.getFullYear(), now.getMonth(), 1);
  // A year on from late last year would be in the future, so it stops at this month
  const move = (months: number) =>
    setMonth(new Date(Math.min(new Date(month.getFullYear(), month.getMonth() + months, 1).getTime(), thisMonth.getTime())));
  const isThisYear = month.getFullYear() === now.getFullYear();
  const isThisMonth = isThisYear && month.getMonth() === now.getMonth();

  return (
    <View style={styles.calendar}>
      <View style={styles.monthRow}>
        <MonthButton icon="play-back" label="Previous year" onPress={() => move(-12)} />
        <MonthButton icon="chevron-back" label="Previous month" onPress={() => move(-1)} />
        <Text style={styles.monthName}>
          {month.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}
        </Text>
        <MonthButton icon="chevron-forward" label="Next month" onPress={() => move(1)} disabled={isThisMonth} />
        <MonthButton icon="play-forward" label="Next year" onPress={() => move(12)} disabled={isThisYear} />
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
  trailName: { fontSize: 18, color: Colors.text, marginBottom: 4 },
  choices: { flexDirection: 'row', gap: 8, marginBottom: 16 },
  choice: { flex: 1, minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  choiceSelected: { borderColor: Colors.primary },
  choiceText: { fontSize: 14, color: Colors.textSecondary },
  choiceTextSelected: { color: Colors.text, fontWeight: '700' },
  timeLabel: { fontSize: 14, color: Colors.textSecondary, marginBottom: 8 },
  time: { flexDirection: 'row', gap: 8, marginBottom: 16 },
  timeField: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', minHeight: 48, borderRadius: Radius.control, paddingHorizontal: 12, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  timeInput: { flex: 1, minWidth: 0, minHeight: 46, color: Colors.text, fontSize: 16 },
  accessory: { flexDirection: 'row', justifyContent: 'flex-end', backgroundColor: Colors.surfaceSecondary, borderTopWidth: 1, borderTopColor: Colors.border },
  done: { minHeight: 44, minWidth: 64, paddingHorizontal: 16, alignItems: 'center', justifyContent: 'center' },
  doneText: { color: Colors.primary, fontSize: 16, fontWeight: '700' },
  timeUnit: { color: Colors.textSecondary, fontSize: 14 },
  calendar: { marginBottom: 16 },
  monthRow: { flexDirection: 'row', alignItems: 'center' },
  monthButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  monthName: { flex: 1, textAlign: 'center', color: Colors.text, fontSize: 15 },
  week: { flexDirection: 'row' },
  weekday: { flex: 1, textAlign: 'center', color: Colors.textSecondary, fontSize: 11, paddingVertical: 4 },
  day: { flex: 1, height: 44, borderRadius: Radius.control, alignItems: 'center', justifyContent: 'center' },
  daySelected: { backgroundColor: Colors.primary },
  dayText: { color: Colors.text, fontSize: 15 },
  dayTextOff: { color: Colors.border },
  dayTextSelected: { color: Colors.onPrimary, fontWeight: '700' },
});
