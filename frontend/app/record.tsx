import React, { useCallback, useEffect, useState } from 'react';
import { AppState, ActivityIndicator, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Stack, router, useFocusEffect } from 'expo-router';
import { Screen } from '../components/Screen';
import { Colors } from '../constants/Colors';
import { confirm, notify } from '../lib/dialogs';
import { formatDuration } from '../lib/format';
import { PRESETS, PRESET_IDS, PresetId } from '../lib/recorder/presets';
import { exportRecording, resumeRecording, startRecording, stopRecording } from '../lib/recorder/recorder';
import type { SessionSummary } from '../lib/recorder/store';
import { flushLive, getStore, liveSessionId } from '../lib/recorder/task';

const REFRESH_MS = 5000;

/** "87" -> 87. Null when empty or not a percentage. */
function parsePct(text: string): number | null {
  const n = Number(text.replace(',', '.'));
  return text.trim() !== '' && n >= 0 && n <= 100 ? n : null;
}

const elapsed = (s: SessionSummary) => formatDuration(((s.endedAt ?? Date.now()) - s.startedAt) / 1000);

// Outside the (app) group on purpose: recording must work with no account and no signal.
export default function Record() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [preset, setPreset] = useState<PresetId>('balanced');
  const [startPct, setStartPct] = useState('');
  const [isBusy, setIsBusy] = useState(false);

  const refresh = useCallback(() => {
    flushLive();
    setSessions(getStore().list());
  }, []);

  // If the system restarted the app mid-hike, Android's foreground service has to be started again
  // from the foreground. Asking again when it is already running changes nothing.
  useEffect(() => {
    if (liveSessionId() !== null) resumeRecording().catch((e) => console.error('Could not restart location updates:', e));
  }, []);

  // Refresh only while someone is looking. The app keeps running in the background during a
  // recording, so a timer left on would use battery and spoil the measurement.
  useFocusEffect(
    useCallback(() => {
      let timer: ReturnType<typeof setInterval> | undefined;
      const update = (state: string) => {
        clearInterval(timer);
        if (state !== 'active') return;
        refresh();
        timer = setInterval(refresh, REFRESH_MS);
      };
      update(AppState.currentState);
      const subscription = AppState.addEventListener('change', update);
      return () => {
        clearInterval(timer);
        subscription.remove();
      };
    }, [refresh])
  );

  const run = async (failure: string, action: () => Promise<void>) => {
    setIsBusy(true);
    try {
      await action();
    } catch (e: any) {
      notify(failure, e.message);
    } finally {
      setIsBusy(false);
      refresh();
    }
  };

  const handleDelete = async (session: SessionSummary) => {
    if (await confirm('Delete recording', 'The track and its battery log will be deleted from this phone.', 'Delete')) {
      getStore().remove(session.id);
      refresh();
    }
  };

  const active = sessions.find((s) => s.endedAt === null);
  const isInterrupted = active !== undefined && liveSessionId() !== active.id;

  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <View style={styles.header}>
        <TouchableOpacity
          onPress={() => (router.canGoBack() ? router.back() : router.replace('/'))}
          style={styles.back}
          accessibilityRole="button"
          accessibilityLabel="Go back"
        >
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        <Text style={styles.title}>Record a hike</Text>
        <View style={styles.back} />
      </View>

      {/* The number pad has no Done key, so dragging or tapping elsewhere closes it */}
      <ScrollView
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        automaticallyAdjustKeyboardInsets
      >
        {active ? (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>{isInterrupted ? 'Recording was interrupted' : `Recording · ${PRESETS[active.preset as PresetId]?.name}`}</Text>
            <Text style={styles.stats}>
              {isInterrupted ? '' : `${elapsed(active)} · `}
              {active.points} points saved
            </Text>
            <Text style={styles.sub}>
              {active.lastPointAt ? `Last point at ${new Date(active.lastPointAt).toLocaleTimeString()}` : 'Waiting for the first point'}
            </Text>
            {!isInterrupted && <Text style={styles.sub}>You can lock the phone. Nothing is uploaded.</Text>}
            {active.lastError && <Text style={styles.error}>{active.lastError}</Text>}
            {isInterrupted && <Button label="Continue recording" disabled={isBusy} onPress={() => run('Could not continue', resumeRecording)} />}
            <Button
              label={isInterrupted ? 'Finish and keep the track' : 'Stop'}
              secondary={isInterrupted}
              disabled={isBusy}
              onPress={() => run('Could not stop', stopRecording)}
            />
          </View>
        ) : (
          <View style={styles.card}>
            {PRESET_IDS.map((id) => (
              <TouchableOpacity
                key={id}
                style={[styles.preset, preset === id && styles.presetSelected]}
                onPress={() => setPreset(id)}
                accessibilityRole="radio"
                accessibilityState={{ checked: preset === id }}
              >
                <Text style={styles.presetName}>{PRESETS[id].name}</Text>
                <Text style={styles.sub}>{PRESETS[id].summary}</Text>
              </TouchableOpacity>
            ))}
            <PctInput label="Battery % now, from the status bar" value={startPct} onChangeText={setStartPct} />
            <Button
              label="Start"
              disabled={isBusy}
              onPress={() =>
                run('Could not start', async () => {
                  await startRecording(preset, parsePct(startPct));
                  setStartPct('');
                })
              }
            />
          </View>
        )}
        {isBusy && <ActivityIndicator color={Colors.primary} />}

        {sessions
          .filter((s) => s.endedAt !== null)
          .map((s) => (
            <PastRecording
              key={s.id}
              session={s}
              disabled={isBusy}
              onEndPct={(pct) => getStore().setEndPct(s.id, pct)}
              onExport={() => run('Could not export', () => exportRecording(s.id))}
              onDelete={() => handleDelete(s)}
            />
          ))}
      </ScrollView>
    </Screen>
  );
}

function PastRecording(props: {
  session: SessionSummary;
  disabled: boolean;
  onEndPct: (pct: number | null) => void;
  onExport: () => void;
  onDelete: () => void;
}) {
  const { session } = props;
  const [endPct, setEndPct] = useState(session.endPct?.toString() ?? '');
  return (
    <View style={styles.card}>
      <Text style={styles.presetName}>{new Date(session.startedAt).toLocaleString()}</Text>
      <Text style={styles.sub}>
        {PRESETS[session.preset as PresetId]?.name ?? session.preset} · {elapsed(session)} · {session.points} points
        {session.startPct === null ? '' : ` · started at ${session.startPct}%`}
      </Text>
      <PctInput
        label="Battery % at the end, from the status bar"
        value={endPct}
        onChangeText={(text) => {
          setEndPct(text);
          props.onEndPct(parsePct(text));
        }}
      />
      <View style={styles.row}>
        <Button label="Export" disabled={props.disabled} onPress={props.onExport} />
        <Button label="Delete" secondary disabled={props.disabled} onPress={props.onDelete} />
      </View>
    </View>
  );
}

function PctInput({ label, value, onChangeText }: { label: string; value: string; onChangeText: (text: string) => void }) {
  const isInvalid = value.trim() !== '' && parsePct(value) === null;
  return (
    <View style={styles.pct}>
      <Text style={[styles.sub, styles.fill]}>{label}</Text>
      <TextInput
        style={[styles.input, isInvalid && styles.inputInvalid]}
        selectTextOnFocus
        value={value}
        onChangeText={onChangeText}
        keyboardType="number-pad"
        maxLength={3}
        placeholder="%"
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={label}
      />
    </View>
  );
}

function Button({ label, onPress, disabled, secondary }: { label: string; onPress: () => void; disabled?: boolean; secondary?: boolean }) {
  return (
    <TouchableOpacity
      style={[styles.button, secondary && styles.buttonSecondary, disabled && styles.disabled]}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
    >
      <Text style={styles.buttonText}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 8 },
  back: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { color: Colors.text, fontSize: 20, fontWeight: '700' },
  content: { padding: 16, gap: 16 },
  card: { backgroundColor: Colors.surface, borderColor: Colors.border, borderWidth: 1, borderRadius: 8, padding: 16, gap: 12 },
  cardTitle: { color: Colors.text, fontSize: 18, fontWeight: '700' },
  stats: { color: Colors.text, fontSize: 24, fontWeight: '700' },
  sub: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20 },
  error: { color: Colors.error, fontSize: 14 },
  preset: { borderColor: Colors.border, borderWidth: 1, borderRadius: 8, padding: 12, gap: 2 },
  presetSelected: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  presetName: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  pct: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  input: { color: Colors.text, borderColor: Colors.border, borderWidth: 1, borderRadius: 8, width: 72, height: 44, textAlign: 'center', fontSize: 16 },
  inputInvalid: { borderColor: Colors.error, color: Colors.error },
  row: { flexDirection: 'row', gap: 12 },
  button: { flexGrow: 1, minHeight: 48, borderRadius: 8, backgroundColor: Colors.primary, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16 },
  buttonSecondary: { backgroundColor: Colors.surfaceSecondary },
  disabled: { opacity: 0.5 },
  buttonText: { color: 'white', fontSize: 16, fontWeight: '700' },
});
