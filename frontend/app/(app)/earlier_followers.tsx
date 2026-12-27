import React, { useCallback, useState } from 'react';
import { Text } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { FollowBackRows, useFollowBacks } from '../../components/FollowBacks';
import { LoadError } from '../../components/LoadError';
import { LoadingBar } from '../../components/LoadingBar';
import { PeopleHeader, peopleStyles } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Spacing } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';

/** Followers approved more than a week ago and never followed back. */
export default function EarlierFollowersScreen() {
  const insets = useSafeAreaInsets();
  usePageTitle('Earlier followers');
  const { earlier, loadFollowBacks, followBack } = useFollowBacks();
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');

  const load = useCallback(() => {
    loadFollowBacks()
      .then(() => setState('ready'))
      .catch(() => setState('failed'));
  }, [loadFollowBacks]);
  useFocusEffect(load);
  useReloadWhenBack(state === 'failed', load);

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="earlier" definition="followers you don't follow" />
      <PageScroll contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}>
        {state === 'loading' ? (
          <LoadingBar style={{ marginTop: 40 }} />
        ) : state === 'failed' ? (
          <LoadError message="Couldn't load them." onRetry={load} />
        ) : earlier.length === 0 ? (
          <Text style={peopleStyles.emptyText}>Nobody here.</Text>
        ) : (
          <FollowBackRows people={earlier} onFollow={followBack} />
        )}
      </PageScroll>
    </Screen>
  );
}
