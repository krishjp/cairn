import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Avatar } from '../../components/Avatar';
import { LoadError } from '../../components/LoadError';
import { LoadingBar } from '../../components/LoadingBar';
import { PageScroll } from '../../components/PageScroll';
import { PeopleHeader } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { usePageTitle } from '../../hooks/usePageTitle';
import { notify } from '../../lib/dialogs';

interface Hiker {
  id: string;
  display_name: string | null;
  username: string;
  avatar: string | null;
}

export default function BlockedScreen() {
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('Blocked hikers');
  const [hikers, setHikers] = useState<Hiker[] | null>(null);
  const [hasError, setHasError] = useState(false);

  const load = useCallback(
    () =>
      api<Hiker[]>('/blocks')
        .then((found) => {
          setHikers(found);
          setHasError(false);
        })
        .catch(() => setHasError(true)),
    [api]
  );
  useEffect(() => {
    load();
  }, [load]);

  const unblock = async (hiker: Hiker) => {
    try {
      await api(`/blocks/${hiker.id}`, { method: 'DELETE' });
      await load();
    } catch (e: any) {
      notify('Couldn’t unblock them', e.message);
    }
  };

  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
        <PeopleHeader word="blocked" definition="Hikers you’ve blocked." />
        <View style={styles.body}>
          {hasError && !hikers ? (
            <LoadError message="Couldn’t load this list." onRetry={load} />
          ) : !hikers ? (
            <LoadingBar />
          ) : hikers.length === 0 ? (
            <Text style={styles.empty}>You haven’t blocked anyone.</Text>
          ) : (
            hikers.map((hiker) => {
              const name = hiker.display_name || hiker.username;
              return (
                <View key={hiker.id} style={styles.row}>
                  <Avatar name={name} picture={hiker.avatar} style={styles.avatar} textStyle={styles.initial} />
                  <View style={styles.names}>
                    <Text style={styles.name} numberOfLines={1}>{name}</Text>
                    <Text style={styles.handle} numberOfLines={1}>@{hiker.username}</Text>
                  </View>
                  <TouchableOpacity style={styles.button} onPress={() => unblock(hiker)} accessibilityRole="button" accessibilityLabel={`Unblock ${name}`}>
                    <Text style={styles.buttonText}>Unblock</Text>
                  </TouchableOpacity>
                </View>
              );
            })
          )}
        </View>
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: Spacing.screen, gap: 12 },
  empty: { color: Colors.textSecondary, fontSize: 16, fontStyle: 'italic' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56 },
  avatar: { width: 44, height: 44, borderRadius: 22, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center' },
  initial: { color: Colors.text, fontSize: 18 },
  names: { flex: 1, minWidth: 0 },
  name: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  handle: { color: Colors.textSecondary, fontSize: 13 },
  button: { minHeight: 44, paddingHorizontal: 16, justifyContent: 'center', borderRadius: Radius.control, borderWidth: 1, borderColor: Colors.border },
  buttonText: { color: Colors.text, fontSize: 14, fontWeight: '600' },
});
