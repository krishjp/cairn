import { useCallback } from 'react';
import { Platform } from 'react-native';
import { useFocusEffect } from 'expo-router';

/** Names the browser tab after the screen. Expo Router leaves the title alone, so screen options can't. */
export function usePageTitle(title: string) {
  useFocusEffect(
    useCallback(() => {
      if (Platform.OS !== 'web') return;
      document.title = `${title} · Cairn`;
      // So a screen without a title of its own doesn't keep this one
      return () => {
        document.title = 'Cairn';
      };
    }, [title])
  );
}
