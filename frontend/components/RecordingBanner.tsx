import React, { useCallback, useState } from 'react';
import { AppState, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router, useFocusEffect } from 'expo-router';
import { Colors } from '../constants/Colors';
import { Radius, Spacing } from '../constants/Layout';
import { RecordingState, formatElapsed, recordingState } from '../lib/recorder/summary';
import { getStore, liveSessionId } from '../lib/recorder/task';

const BANNERS = {
  recording: { icon: 'radio-button-on', color: Colors.primary, title: 'Recording your hike', sub: 'Open to pause or finish' },
  paused: { icon: 'pause-circle', color: Colors.text, title: 'Hike paused', sub: 'Open to resume or finish' },
  interrupted: { icon: 'warning-outline', color: Colors.error, title: 'Recording interrupted', sub: 'Open to continue or finish' },
} as const;

/** Says that a hike is being recorded, paused or interrupted, and leads to the recorder. */
export function RecordingBanner() {
  const [status, setStatus] = useState<{ state: RecordingState; pausedFor: number } | null>(null);

  // Checked when the screen or the app comes forward, with no timer
  useFocusEffect(
    useCallback(() => {
      const check = () => {
        try {
          const active = getStore().active();
          const state = recordingState(active, liveSessionId());
          setStatus(state && { state, pausedFor: Date.now() - (active?.pausedAt ?? Date.now()) });
        } catch (e) {
          console.error('Could not read recordings:', e);
        }
      };
      check();
      const subscription = AppState.addEventListener('change', check);
      return () => subscription.remove();
    }, [])
  );

  if (!status) return null;
  const { state, pausedFor } = status;
  const banner = BANNERS[state];
  return (
    <TouchableOpacity style={[styles.banner, { borderColor: banner.color }]} onPress={() => router.push('/record')} accessibilityRole="button">
      <Ionicons name={banner.icon} size={20} color={banner.color} />
      <View style={styles.words}>
        <Text style={styles.title}>{state === 'paused' ? `${banner.title} · ${formatElapsed(pausedFor)}` : banner.title}</Text>
        <Text style={styles.sub}>{banner.sub}</Text>
      </View>
      <Ionicons name="chevron-forward" size={20} color={Colors.textSecondary} />
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.gap,
    minHeight: 56,
    marginHorizontal: Spacing.screen,
    marginBottom: Spacing.gap,
    paddingHorizontal: Spacing.card,
    paddingVertical: 8,
    borderWidth: 1,
    borderRadius: Radius.card,
    backgroundColor: Colors.surface,
  },
  words: { flex: 1 },
  title: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  sub: { color: Colors.textSecondary, fontSize: 13 },
});
