import React, { useCallback, useState } from 'react';
import { Text, View } from 'react-native';
import { PageScroll } from './PageScroll';
import { useFocusEffect } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { Colors } from '../constants/Colors';
import { confirm, notify } from '../lib/dialogs';
import { LoadError } from './LoadError';
import { matchesPerson, PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from './People';
import { SCROLL_EDGES, Screen } from './Screen';
import { usePageTitle } from '../hooks/usePageTitle';
import { useReloadWhenBack } from '../hooks/useReloadWhenBack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { DISMISS_KEYBOARD, Spacing } from '../constants/Layout';
import { LoadingBar } from './LoadingBar';

const COPY = {
  followers: { definition: 'hikers tracking you', empty: 'No one is following you yet.', action: 'Remove',
    warning: (name: string) => `${name} will no longer follow you, and would have to follow you again.` },
  following: { definition: 'hikers you track', empty: "You aren't following anyone yet.", action: 'Unfollow',
    warning: (name: string) => `You'll stop following ${name}. If their account is private, you'd have to ask again.` },
};

export function FollowList({ kind }: { kind: 'followers' | 'following' }) {
  const { api } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [people, setPeople] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);
  const copy = COPY[kind];
  const insets = useSafeAreaInsets();
  usePageTitle(kind === 'followers' ? 'Followers' : 'Following');

  const load = useCallback(() => {
    api('/users/friends')
      .then((data) => {
        setPeople(data[kind] ?? []);
        setHasError(false);
      })
      .catch(() => setHasError(true))
      .finally(() => setIsLoading(false));
  }, [api, kind]);

  useFocusEffect(load);
  useReloadWhenBack(hasError && people.length === 0, load);

  const handleRemove = async (person: any) => {
    const name = person.display_name || person.username || 'This hiker';
    if (!(await confirm(`${copy.action} ${name}?`, copy.warning(name), copy.action))) return;
    const userId = person.id;
    try {
      if (kind === 'followers') await api(`/users/followers/${userId}`, { method: 'DELETE' });
      else await api(`/users/unfollow/${userId}`, { method: 'POST' });
      setPeople((prev) => prev.filter((p) => p.id !== userId));
    } catch (e: any) {
      notify(`${copy.action} failed`, e.message);
    }
  };

  const visible = people.filter((p) => matchesPerson(p, searchQuery));

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word={kind} definition={copy.definition} />
      <SearchField placeholder={`search ${kind}...`} value={searchQuery} onChangeText={setSearchQuery} />
      <PageScroll
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode={DISMISS_KEYBOARD} automaticallyAdjustKeyboardInsets
      >
        {isLoading ? (
          <LoadingBar style={{ marginTop: 40 }} />
        ) : hasError && people.length === 0 ? (
          <LoadError message="Couldn't load this list." onRetry={load} />
        ) : visible.length === 0 ? (
          <Text style={peopleStyles.emptyText}>{searchQuery ? 'No hikers match your search.' : copy.empty}</Text>
        ) : (
          <View style={peopleStyles.card}>
            {visible.map((person) => (
              <PersonRow key={person.id} userId={person.id} name={person.display_name} username={person.username}>
                <SmallButton label={copy.action} variant="danger" onPress={() => handleRemove(person)} />
              </PersonRow>
            ))}
          </View>
        )}
      </PageScroll>
    </Screen>
  );
}
