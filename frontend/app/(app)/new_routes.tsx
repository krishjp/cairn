import React, { useCallback, useState } from 'react';
import { ActivityIndicator, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { Redirect, useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { LineMap } from '../../components/LineMap';
import { LoadError } from '../../components/LoadError';
import { PeopleHeader, peopleStyles } from '../../components/People';
import { FlaggedTrail, StartReview } from '../../components/StartReview';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { SheetButton, sheetStyles } from '../../components/Sheet';
import { Colors } from '../../constants/Colors';
import { Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { useFocusBorder } from '../../hooks/useFocusBorder';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { usePageTitle } from '../../hooks/usePageTitle';
import { formatMiles } from '../../lib/format';
import type { LinePoint } from '../../lib/trailMap';

interface NewRoute {
  activity_id: string;
  name: string;
  username: string;
  length_m: number;
  line: LinePoint[];
  trails: { name: string; share: number; covered: number }[];
}

/** Where admins approve the routes that hikers named, and answer for imported trails. */
export default function NewRoutesScreen() {
  const { api, user } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('New routes');
  const [routes, setRoutes] = useState<NewRoute[] | null>(null);
  const [total, setTotal] = useState(0);
  const [flagged, setFlagged] = useState<{ total: number; items: FlaggedTrail[] }>({ total: 0, items: [] });
  const [hasError, setHasError] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const load = useCallback(
    () =>
      Promise.all([
        api<{ total: number; items: NewRoute[] }>('/admin/proposals'),
        api<{ total: number; items: FlaggedTrail[] }>('/admin/approaches', { query: { limit: 1 } }),
      ])
        .then(([named, imported]) => {
          setRoutes(named.items);
          setTotal(named.total);
          setFlagged(imported);
          setHasError(false);
        })
        .catch(() => setHasError(true)),
    [api]
  );
  useFocusEffect(
    useCallback(() => {
      if (user?.isAdmin) load();
    }, [load, user?.isAdmin])
  );

  if (!user?.isAdmin) return <Redirect href="/dashboard" />;

  const refresh = () => {
    setIsRefreshing(true);
    load().finally(() => setIsRefreshing(false));
  };

  // One at a time: each has a map, and phones only draw a few of those at once
  const route = routes?.[0];
  const trail = flagged.items[0];
  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="new routes" definition={route || !trail ? 'named by hikers' : 'imported trails'} />
      <ScrollView
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets
        refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
      >
        {hasError ? (
          <LoadError message="Couldn't load the new routes." onRetry={load} />
        ) : !routes ? (
          <ActivityIndicator size="large" color={Colors.primary} style={styles.loading} />
        ) : !route && trail ? (
          <>
            {flagged.total > 1 && <Text style={sheetStyles.sub}>{flagged.total} imported trails to check. This one is missing the most.</Text>}
            <StartReview key={trail.route_id} trail={trail} onDone={load} />
          </>
        ) : !route ? (
          <Text style={peopleStyles.emptyText}>No routes are waiting.</Text>
        ) : (
          <>
            {total > 1 && <Text style={sheetStyles.sub}>{total} routes are waiting. This one has waited longest.</Text>}
            <Review key={route.activity_id} route={route} onDone={load} />
          </>
        )}
      </ScrollView>
    </Screen>
  );
}

function Review({ route, onDone }: { route: NewRoute; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [name, setName] = useState(route.name);
  const [note, setNote] = useState('');
  const [isDeclining, setIsDeclining] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = (action: 'approve' | 'decline', body: object) =>
    run(async () => {
      setError(null);
      try {
        await api(`/admin/proposals/${route.activity_id}/${action}`, { method: 'POST', body });
      } catch (e: any) {
        setError(e.message);
        return;
      }
      await onDone();
    });

  return (
    <View style={styles.card}>
      <LineMap line={route.line} />
      <Text style={styles.facts}>
        {formatMiles(route.length_m)}, named by @{route.username}
      </Text>
      {route.trails.length > 0 && (
        <View style={styles.trails}>
          <Text style={styles.label}>Trails it goes along</Text>
          {route.trails.map((trail) => (
            <Text key={trail.name} style={styles.trail}>
              {trail.name}: {Math.round(trail.covered * 100)}% of the trail, {Math.round(trail.share * 100)}% of this route
            </Text>
          ))}
        </View>
      )}
      {isDeclining ? (
        <>
          <Field label="Why not? The hiker sees this." value={note} onChange={setNote} maxLength={300} placeholder="Like: this is Boat Trail" />
          {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
          <SheetButton label="Decline this route" onPress={() => send('decline', { note })} disabled={isBusy} />
          <SheetButton quiet label="Back" onPress={() => setIsDeclining(false)} disabled={isBusy} />
        </>
      ) : (
        <>
          <Field label="Name everyone will see" value={name} onChange={setName} maxLength={100} />
          {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
          <SheetButton label="Approve" onPress={() => send('approve', { name: name.trim() })} disabled={isBusy || name.trim().length < 3} />
          <SheetButton quiet label="Decline" onPress={() => setIsDeclining(true)} disabled={isBusy} />
        </>
      )}
    </View>
  );
}

function Field({ label, value, onChange, maxLength, placeholder }: { label: string; value: string; onChange: (text: string) => void; maxLength: number; placeholder?: string }) {
  const { focusStyle, focusProps } = useFocusBorder();
  return (
    <>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        style={[styles.input, focusStyle, { outlineStyle: 'none' } as any]}
        {...focusProps}
        value={value}
        onChangeText={onChange}
        maxLength={maxLength}
        placeholder={placeholder}
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={label}
      />
    </>
  );
}

const styles = StyleSheet.create({
  loading: { marginTop: 40 },
  card: { padding: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.surface },
  facts: { fontSize: 16, color: Colors.text, marginBottom: 16 },
  trails: { marginBottom: 16 },
  trail: { fontSize: 14, lineHeight: 21, color: Colors.text },
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 6 },
  input: { minHeight: 48, marginBottom: 16, paddingHorizontal: 12, fontSize: 16, color: Colors.text, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
});
