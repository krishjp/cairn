import React, { useCallback, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useAuth } from '../../context/AuthContext';
import { Colors } from '../../constants/Colors';
import { matchesPerson, PeopleHeader, peopleStyles, PersonRow, SearchField, SmallButton } from '../../components/People';
import { Screen } from '../../components/Screen';
import { notify } from '../../lib/dialogs';

export default function RequestsScreen() {
  const { api } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [incoming, setIncoming] = useState<any[]>([]);
  const [outgoing, setOutgoing] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);

  useFocusEffect(
    useCallback(() => {
      Promise.all([api('/users/requests'), api('/users/friends')])
        .then(([requests, friends]) => {
          setIncoming(requests);
          setOutgoing(friends.sent ?? []);
          setHasError(false);
        })
        .catch(() => setHasError(true))
        .finally(() => setIsLoading(false));
    }, [api])
  );

  const respond = async (followerId: string, action: 'approve' | 'reject') => {
    try {
      await api(`/users/requests/${followerId}/${action}`, { method: 'POST' });
      setIncoming((prev) => prev.filter((r) => r.follower_id !== followerId));
    } catch (e: any) {
      notify(`Couldn't ${action} request`, e.message);
    }
  };

  const cancelOutgoing = async (userId: string) => {
    try {
      await api(`/users/unfollow/${userId}`, { method: 'POST' });
      setOutgoing((prev) => prev.filter((u) => u.id !== userId));
    } catch (e: any) {
      notify("Couldn't cancel request", e.message);
    }
  };

  const visibleIncoming = incoming.filter((p) => matchesPerson(p, searchQuery));
  const visibleOutgoing = outgoing.filter((p) => matchesPerson(p, searchQuery));

  return (
    <Screen>
      <PeopleHeader word="requests" definition="pending connections" />
      <SearchField placeholder="search requests..." value={searchQuery} onChangeText={setSearchQuery} />
      <ScrollView contentContainerStyle={peopleStyles.scrollContent} keyboardShouldPersistTaps="handled">
        {isLoading ? (
          <ActivityIndicator size="large" color={Colors.primary} style={{ marginTop: 40 }} />
        ) : hasError ? (
          <Text style={peopleStyles.emptyText}>Couldn't load your requests. Please try again.</Text>
        ) : (
          <>
            <View style={styles.section}>
              <Text style={styles.sectionTitle}>Incoming Requests</Text>
              {visibleIncoming.length === 0 ? (
                <Text style={peopleStyles.emptyText}>No incoming requests.</Text>
              ) : (
                <View style={peopleStyles.card}>
                  {visibleIncoming.map((request) => (
                    <PersonRow key={request.follower_id} name={request.display_name} username={request.username}>
                      <SmallButton label="Approve" variant="primary" onPress={() => respond(request.follower_id, 'approve')} />
                      <SmallButton label="Decline" icon="close" onPress={() => respond(request.follower_id, 'reject')} />
                    </PersonRow>
                  ))}
                </View>
              )}
            </View>

            <View style={styles.section}>
              <Text style={styles.sectionTitle}>Outgoing Requests</Text>
              {visibleOutgoing.length === 0 ? (
                <Text style={peopleStyles.emptyText}>No outgoing requests.</Text>
              ) : (
                <View style={peopleStyles.card}>
                  {visibleOutgoing.map((person) => (
                    <PersonRow key={person.id} name={person.display_name} username={person.username}>
                      <SmallButton label="Cancel" variant="danger" onPress={() => cancelOutgoing(person.id)} />
                    </PersonRow>
                  ))}
                </View>
              )}
            </View>
          </>
        )}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  section: { marginBottom: 32 },
  sectionTitle: { fontSize: 12, fontWeight: '700', color: Colors.textSecondary, textTransform: 'uppercase', letterSpacing: 1.5, marginBottom: 12 },
});
