import React, { useCallback, useState } from 'react';
import { ActivityIndicator, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { Colors } from '../constants/Colors';
import { notify } from '../lib/dialogs';
import { matchesPerson, PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from './People';
import { Screen } from './Screen';

const COPY = {
  followers: { definition: 'hikers tracking you', empty: 'No one is following you yet.', action: 'Remove' },
  following: { definition: 'hikers you track', empty: "You aren't following anyone yet.", action: 'Unfollow' },
};

export function FollowList({ kind }: { kind: 'followers' | 'following' }) {
  const { api } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [people, setPeople] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);
  const copy = COPY[kind];

  useFocusEffect(
    useCallback(() => {
      api('/users/friends')
        .then((data) => {
          setPeople(data[kind] ?? []);
          setHasError(false);
        })
        .catch(() => setHasError(true))
        .finally(() => setIsLoading(false));
    }, [api, kind])
  );

  const handleRemove = async (userId: string) => {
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
    <Screen>
      <PeopleHeader word={kind} definition={copy.definition} />
      <SearchField placeholder={`search ${kind}...`} value={searchQuery} onChangeText={setSearchQuery} />
      <ScrollView contentContainerStyle={peopleStyles.scrollContent} keyboardShouldPersistTaps="handled">
        {isLoading ? (
          <ActivityIndicator size="large" color={Colors.primary} style={{ marginTop: 40 }} />
        ) : visible.length === 0 ? (
          <Text style={peopleStyles.emptyText}>
            {hasError ? "Couldn't load this list. Please try again." : searchQuery ? 'No hikers match your search.' : copy.empty}
          </Text>
        ) : (
          <View style={peopleStyles.card}>
            {visible.map((person) => (
              <PersonRow key={person.id} name={person.display_name} username={person.username}>
                <SmallButton label={copy.action} onPress={() => handleRemove(person.id)} />
              </PersonRow>
            ))}
          </View>
        )}
      </ScrollView>
    </Screen>
  );
}
