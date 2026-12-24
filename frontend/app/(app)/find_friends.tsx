import React, { useRef, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useAuth } from '../../context/AuthContext';
import { PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from '../../components/People';
import { Screen } from '../../components/Screen';
import { notify } from '../../lib/dialogs';

export default function FindFriendsScreen() {
  const { api } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const latestQuery = useRef('');

  const handleSearch = async (text: string) => {
    setSearchQuery(text);
    const query = text.trim().replace(/^@/, '');
    latestQuery.current = query;
    if (query.length < 2) {
      setResults([]);
      setIsSearching(false);
      return;
    }

    setIsSearching(true);
    try {
      const data = await api('/users/search', { query: { query } });
      // Ignore a slow response to an older query
      if (latestQuery.current === query) setResults(data);
    } catch (e) {
      console.error('Search failed:', e);
    } finally {
      if (latestQuery.current === query) setIsSearching(false);
    }
  };

  const toggleFollow = async (person: any) => {
    try {
      let status: string | null = null;
      if (person.follow_status) {
        // The unfollow endpoint also cancels a pending request
        await api(`/users/unfollow/${person.id}`, { method: 'POST' });
      } else {
        status = (await api(`/users/follow/${person.id}`, { method: 'POST' })).status;
      }
      setResults((prev) => prev.map((p) => (p.id === person.id ? { ...p, follow_status: status } : p)));
    } catch (e: any) {
      notify('Something went wrong', e.message);
    }
  };

  const followLabel = (person: any) => {
    if (person.follow_status === 'accepted') return 'Following';
    if (person.follow_status === 'pending') return 'Requested';
    return person.is_private ? 'Request' : 'Follow';
  };

  return (
    <Screen>
      <PeopleHeader word="find hikers" definition="grow your circle" />
      <SearchField
        placeholder="name or @username..."
        value={searchQuery}
        onChangeText={handleSearch}
        isSearching={isSearching}
        autoFocus
      />
      <ScrollView contentContainerStyle={peopleStyles.scrollContent} keyboardShouldPersistTaps="handled">
        {results.length > 0 ? (
          <View style={peopleStyles.card}>
            {results.map((person) => (
              <PersonRow key={person.id} name={person.display_name} username={person.username}>
                <SmallButton
                  label={followLabel(person)}
                  variant={person.follow_status ? 'quiet' : 'primary'}
                  onPress={() => toggleFollow(person)}
                />
              </PersonRow>
            ))}
          </View>
        ) : searchQuery.trim().length >= 2 && !isSearching ? (
          <Text style={peopleStyles.emptyText}>No hikers found matching "{searchQuery}"</Text>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
