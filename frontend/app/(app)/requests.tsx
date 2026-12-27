import React, { useCallback, useState } from 'react';
import { RefreshControl, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { router, useFocusEffect } from 'expo-router';
import { useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { matchesPerson, PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { LoadError } from '../../components/LoadError';
import { notify } from '../../lib/dialogs';
import { DISMISS_KEYBOARD, Spacing } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { LoadingBar } from '../../components/LoadingBar';
import { FollowBackRows, useFollowBacks } from '../../components/FollowBacks';

export default function RequestsScreen() {
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  const [isRefreshing, setIsRefreshing] = useState(false);
  usePageTitle('Requests');
  const [searchQuery, setSearchQuery] = useState('');
  const [incoming, setIncoming] = useState<any[]>([]);
  const [outgoing, setOutgoing] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);
  const { recent, earlier, loadFollowBacks, followBack } = useFollowBacks();

  const load = useCallback(() => {
    return Promise.all([api('/users/requests'), api('/users/friends'), loadFollowBacks()])
      .then(([requests, friends]) => {
        setIncoming(requests);
        setOutgoing(friends.sent ?? []);
        setHasError(false);
      })
      .catch(() => setHasError(true))
      .finally(() => setIsLoading(false));
  }, [api, loadFollowBacks]);

  useFocusEffect(
    useCallback(() => {
      load();
    }, [load])
  );

  useReloadWhenBack(hasError, load);

  const refresh = () => {
    setIsRefreshing(true);
    load().finally(() => setIsRefreshing(false));
  };

  const respond = async (followerId: string, action: 'approve' | 'reject') => {
    try {
      await api(`/users/requests/${followerId}/${action}`, { method: 'POST' });
      setIncoming((prev) => prev.filter((r) => r.follower_id !== followerId));
      // Who was approved is offered below, to be followed back
      if (action === 'approve') loadFollowBacks().catch(() => {});
    } catch (e: any) {
      notify(`Couldn't ${action} request`, e.message);
    }
  };

  const cancelOutgoing = async (userId: string) => {
    try {
      const { status } = await api(`/users/unfollow/${userId}`, { method: 'POST', query: { pending_only: true } });
      if (status === 'accepted') notify('Already approved', "You're now following them.");
      setOutgoing((prev) => prev.filter((u) => u.id !== userId));
    } catch (e: any) {
      notify("Couldn't cancel request", e.message);
    }
  };

  const visibleIncoming = incoming.filter((p) => matchesPerson(p, searchQuery));
  const visibleOutgoing = outgoing.filter((p) => matchesPerson(p, searchQuery));

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="requests" definition="pending connections" />
      <SearchField placeholder="search requests..." value={searchQuery} onChangeText={setSearchQuery} />
      <PageScroll
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode={DISMISS_KEYBOARD} automaticallyAdjustKeyboardInsets
        refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
      >
        {isLoading ? (
          <LoadingBar style={{ marginTop: 40 }} />
        ) : hasError ? (
          <LoadError message="Couldn't load your requests." onRetry={load} />
        ) : (
          <>
            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Incoming Requests</Text>
              {visibleIncoming.length === 0 ? (
                <Text style={peopleStyles.emptyText}>No incoming requests.</Text>
              ) : (
                <View style={peopleStyles.card}>
                  {visibleIncoming.map((request) => (
                    <PersonRow key={request.follower_id} userId={request.follower_id} name={request.display_name} username={request.username} picture={request.avatar}>
                      <SmallButton label="Approve" variant="primary" onPress={() => respond(request.follower_id, 'approve')} />
                      <SmallButton label="Decline" icon="close" onPress={() => respond(request.follower_id, 'reject')} />
                    </PersonRow>
                  ))}
                </View>
              )}
            </View>

            {recent.some((p) => matchesPerson(p, searchQuery)) && (
              <View style={styles.section}>
                <Text style={styles.sectionTitle} accessibilityRole="header">Follow Back</Text>
                <FollowBackRows people={recent.filter((p) => matchesPerson(p, searchQuery))} onFollow={(id) => followBack(id).then(load)} />
              </View>
            )}

            <View style={styles.section}>
              <Text style={styles.sectionTitle} accessibilityRole="header">Outgoing Requests</Text>
              {visibleOutgoing.length === 0 ? (
                <Text style={peopleStyles.emptyText}>No outgoing requests.</Text>
              ) : (
                <View style={peopleStyles.card}>
                  {visibleOutgoing.map((person) => (
                    <PersonRow key={person.id} userId={person.id} name={person.display_name} username={person.username} picture={person.avatar}>
                      <SmallButton label="Cancel" variant="danger" onPress={() => cancelOutgoing(person.id)} />
                    </PersonRow>
                  ))}
                </View>
              )}
            </View>

            {earlier.length > 0 && (
              <TouchableOpacity style={styles.earlier} onPress={() => router.push('/earlier_followers')} accessibilityRole="button">
                <Text style={styles.earlierText}>Earlier followers you don't follow ({earlier.length})</Text>
              </TouchableOpacity>
            )}
          </>
        )}
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  section: { marginBottom: Spacing.section },
  earlier: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  earlierText: { color: Colors.textSecondary, fontSize: 13 },
  sectionTitle: { fontSize: 12, fontWeight: '700', color: Colors.textSecondary, textTransform: 'uppercase', letterSpacing: 1.5, marginBottom: 12 },
});
