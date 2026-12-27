import React, { useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useAuth } from '../../context/AuthContext';
import { PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { LoadError } from '../../components/LoadError';
import { confirm, notify } from '../../lib/dialogs';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { DISMISS_KEYBOARD, Spacing } from '../../constants/Layout';

export default function FindFriendsScreen() {
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('Find hikers');
  const [searchQuery, setSearchQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [hasError, setHasError] = useState(false);
  const latestQuery = useRef('');

  const handleSearch = async (text: string) => {
    setSearchQuery(text);
    const query = text.trim().replace(/^@/, '');
    latestQuery.current = query;
    setHasError(false);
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
      if (latestQuery.current === query) {
        setResults([]);
        setHasError(true);
      }
    } finally {
      if (latestQuery.current === query) setIsSearching(false);
    }
  };

  useReloadWhenBack(hasError, () => handleSearch(searchQuery));

  const toggleFollow = async (person: any) => {
    const name = person.display_name || person.username || 'this hiker';
    const warning = `You'll stop following ${name}. If their account is private, you'd have to ask again.`;
    if (person.follow_status === 'accepted' && !(await confirm(`Unfollow ${name}?`, warning, 'Unfollow'))) return;
    if (person.follow_status === 'pending' && !(await confirm(`Cancel your request to ${name}?`, "They won't see it any more.", 'Cancel request'))) return;
    try {
      let status: string | null = null;
      if (person.follow_status) {
        // Cancelling must not undo a follow that was approved since the search
        const pendingOnly = person.follow_status === 'pending';
        status = (await api(`/users/unfollow/${person.id}`, { method: 'POST', query: { pending_only: pendingOnly } })).status;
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
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="find hikers" definition="grow your circle" />
      <SearchField
        placeholder="name or @username..."
        value={searchQuery}
        onChangeText={handleSearch}
        isSearching={isSearching}
        autoFocus
      />
      <PageScroll
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode={DISMISS_KEYBOARD} automaticallyAdjustKeyboardInsets
      >
        {results.length > 0 ? (
          <View style={peopleStyles.card}>
            {results.map((person) => (
              <PersonRow key={person.id} userId={person.id} name={person.display_name} username={person.username} picture={person.avatar}>
                <SmallButton
                  label={followLabel(person)}
                  variant={person.follow_status ? 'quiet' : 'primary'}
                  onPress={() => toggleFollow(person)}
                />
              </PersonRow>
            ))}
          </View>
        ) : hasError ? (
          <LoadError message="Couldn't search for hikers." onRetry={() => handleSearch(searchQuery)} />
        ) : searchQuery.trim().replace(/^@/, '').length < 2 ? (
          <Text style={peopleStyles.emptyText}>Type at least two letters of a name or @username to find hikers you know.</Text>
        ) : !isSearching ? (
          <Text style={peopleStyles.emptyText}>No hikers found matching "{searchQuery}"</Text>
        ) : null}
      </PageScroll>
    </Screen>
  );
}
