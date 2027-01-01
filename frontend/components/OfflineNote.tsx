import React, { useEffect } from 'react';
import { AppState, StyleSheet, Text, View } from 'react-native';
import { usePathname } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { useIsOffline } from '../hooks/useIsOffline';
import { canReachServer } from '../lib/api';
import { useHasBottomBar } from '../lib/bottomBar';
import { ACTIONS_HEIGHT } from './TrailActions';

const CHECK_EVERY_MS = 15_000;

/** A small note on every page while Ometto can't be reached. */
export function OfflineNote() {
  const isOffline = useIsOffline();
  const insets = useSafeAreaInsets();
  const path = usePathname();
  const hasBar = useHasBottomBar();
  // Recording needs no connection, so nothing is said or checked there, which also saves battery
  const isShown = isOffline && path !== '/record';

  useEffect(() => {
    if (!isShown) return;
    // The answer itself takes the note away
    const check = () => {
      if (AppState.currentState === 'active') canReachServer();
    };
    const timer = setInterval(check, CHECK_EVERY_MS);
    const subscription = AppState.addEventListener('change', check);
    return () => {
      clearInterval(timer);
      subscription.remove();
    };
  }, [isShown]);

  if (!isShown) return null;
  return (
    <View style={[styles.place, { bottom: insets.bottom + 4 + (hasBar ? ACTIONS_HEIGHT : 0) }]} pointerEvents="none">
      <View style={styles.note} accessible accessibilityRole="alert" accessibilityLabel="Offline">
        <Ionicons name="cloud-offline-outline" size={14} color={Colors.textSecondary} />
        <Text style={styles.text}>Offline</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  place: { position: 'absolute', left: 0, right: 0, alignItems: 'center' },
  note: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderWidth: 1,
    borderColor: Colors.border,
    borderRadius: 16,
    backgroundColor: Colors.surface,
  },
  text: { color: Colors.textSecondary, fontSize: 13 },
});
