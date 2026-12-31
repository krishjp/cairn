import React from 'react';
import { Platform, StyleSheet, View } from 'react-native';
import type { BottomTabBarProps } from '@react-navigation/bottom-tabs';
import { router } from 'expo-router';
import { useIsWide } from '../hooks/useWide';
import { TrailAction, TrailActions } from './TrailActions';

const TABS = {
  dashboard: { label: 'Home', icon: 'home' },
  explore: { label: 'Explore', icon: 'search' },
} as const;

/** The list beside the map on a wide window. The bar stays under it there, off the map. */
export const EXPLORE_PANEL = 380;

/** The bar of Home and Explore, with the buttons that trails and reviews have. */
export function TabBar({ state, navigation }: BottomTabBarProps) {
  const isWide = useIsWide();
  const current = state.routes[state.index].name;
  return (
    <View style={[styles.place, isWide && current === 'explore' && { right: undefined, width: EXPLORE_PANEL }]} pointerEvents="box-none">
      <TrailActions>
        <View style={styles.tabs}>
          {state.routes.map((route, index) => {
            const tab = TABS[route.name as keyof typeof TABS];
            if (!tab) return null;
            const isOn = index === state.index;
            const open = () => {
              const event = navigation.emit({ type: 'tabPress', target: route.key, canPreventDefault: true });
              if (!isOn && !event.defaultPrevented) navigation.navigate(route.name);
            };
            return <TrailAction key={route.key} icon={isOn ? tab.icon : `${tab.icon}-outline`} label={tab.label} isTab isOn={isOn} onPress={open} />;
          })}
          {/* The browser can't record */}
          {Platform.OS !== 'web' && <TrailAction icon="footsteps" label="Record" isMain onPress={() => router.push('/record')} />}
        </View>
      </TrailActions>
    </View>
  );
}

const styles = StyleSheet.create({
  place: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  tabs: { flex: 1, flexDirection: 'row', gap: 6, maxWidth: 440, marginHorizontal: 'auto' },
});
