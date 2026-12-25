import React, { useCallback, useState } from 'react';
import { RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Redirect, useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { EndReview, LongTrail } from '../../components/EndReview';
import { LineMap } from '../../components/LineMap';
import { LoadError } from '../../components/LoadError';
import { PeopleHeader, SearchField, peopleStyles } from '../../components/People';
import { OfficialReview, OfficialTrail } from '../../components/OfficialReview';
import { ReviewField } from '../../components/ReviewField';
import { FlaggedTrail, StartReview } from '../../components/StartReview';
import { Match, WaitingMatches } from '../../components/WaitingSearch';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { SheetButton, sheetStyles } from '../../components/Sheet';
import { Colors } from '../../constants/Colors';
import { DISMISS_KEYBOARD, Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useTopOnChange } from '../../hooks/useTopOnChange';
import { formatMiles } from '../../lib/format';
import type { LinePoint } from '../../lib/trailMap';
import { LoadingBar } from '../../components/LoadingBar';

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
  const [long, setLong] = useState<{ total: number; items: LongTrail[] }>({ total: 0, items: [] });
  const [official, setOfficial] = useState<{ total: number; items: OfficialTrail[] }>({ total: 0, items: [] });
  const [hasError, setHasError] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  // A search replaces the queue, until it is cleared
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<Match | null>(null);
  const search = query.trim();

  const load = useCallback(
    () =>
      Promise.all([
        api<{ total: number; items: NewRoute[] }>('/admin/proposals'),
        api<{ total: number; items: FlaggedTrail[] }>('/admin/approaches', { query: { limit: 1 } }),
        api<{ total: number; items: LongTrail[] }>('/admin/ends', { query: { limit: 1 } }),
        api<{ total: number; items: OfficialTrail[] }>('/admin/official', { query: { limit: 1 } }),
      ])
        .then(([named, imported, passing, compared]) => {
          setRoutes(named.items);
          setTotal(named.total);
          setFlagged(imported);
          setLong(passing);
          setOfficial(compared);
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

  useReloadWhenBack(hasError, load);

  // One at a time: each has a map, and phones only draw a few of those at once
  const route = routes?.[0];
  const trail = flagged.items[0];
  const longer = long.items[0];
  const other = official.items[0];
  // The same total as on the profile, which covers all four kinds
  const inAll = total + flagged.total + long.total + official.total;
  const kinds = [
    [total, 'new name', 'new names'],
    [flagged.total, 'trail start', 'trail starts'],
    [long.total, 'trail end', 'trail ends'],
    [official.total, 'official map', 'official maps'],
  ] as const;
  const breakdown = kinds.filter(([count]) => count > 0).map(([count, one, many]) => `${count} ${count === 1 ? one : many}`);
  const scroller = useTopOnChange([route?.activity_id, trail?.route_id, longer?.route_id, other?.id, picked?.item.name].join());

  if (!user?.isAdmin) return <Redirect href="/dashboard" />;

  const refresh = () => {
    setIsRefreshing(true);
    load().finally(() => setIsRefreshing(false));
  };

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="new routes" definition={route || !(trail || longer || other) ? 'named by hikers' : 'imported trails'} />
      <ScrollView
        ref={scroller}
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode={DISMISS_KEYBOARD} automaticallyAdjustKeyboardInsets
        refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
      >
        {(inAll > 1 || search !== '') && (
          <SearchField placeholder="search waiting trails..." value={query} onChangeText={(text) => { setQuery(text); setPicked(null); }} />
        )}
        {!search && !hasError && routes && inAll > 1 && <Text style={sheetStyles.sub}>{inAll} waiting: {breakdown.join(', ')}.</Text>}
        {picked ? (
          <>
            <SheetButton label="Back to the results" quiet onPress={() => setPicked(null)} />
            <Picked match={picked} onDone={() => load().then(() => setPicked(null))} />
          </>
        ) : search ? (
          <WaitingMatches query={search} onPick={setPicked} />
        ) : hasError ? (
          <LoadError message="Couldn't load the new routes." onRetry={load} />
        ) : !routes ? (
          <LoadingBar style={styles.loading} />
        ) : !route && trail ? (
          <>
            {flagged.total > 1 && <Text style={sheetStyles.sub}>Trail starts come first. This one is missing the most.</Text>}
            <StartReview key={trail.route_id} trail={trail} onDone={load} />
          </>
        ) : !route && longer ? (
          <>
            <Text style={sheetStyles.sub}>This trail goes on past the place it is named after.</Text>
            <EndReview key={longer.route_id} trail={longer} onDone={load} />
          </>
        ) : !route && other ? (
          <>
            <Text style={sheetStyles.sub}>Compare this trail with the official map.</Text>
            <OfficialReview key={other.id} trail={other} onDone={load} />
          </>
        ) : !route ? (
          <Text style={peopleStyles.emptyText}>No routes are waiting.</Text>
        ) : (
          <>
            {total > 1 && <Text style={sheetStyles.sub}>New names come first. This one has waited longest.</Text>}
            <Review key={route.activity_id} route={route} onDone={load} />
          </>
        )}
      </ScrollView>
    </Screen>
  );
}

/** The review of one search result. */
function Picked({ match: { kind, item }, onDone }: { match: Match; onDone: () => Promise<void> }) {
  if (kind === 'proposals') return <Review route={item as NewRoute} onDone={onDone} />;
  if (kind === 'approaches') return <StartReview trail={item as FlaggedTrail} onDone={onDone} />;
  if (kind === 'ends') return <EndReview trail={item as LongTrail} onDone={onDone} />;
  return <OfficialReview trail={item as OfficialTrail} onDone={onDone} />;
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
          <ReviewField label="Why not? The hiker sees this." value={note} onChange={setNote} maxLength={300} placeholder="Like: this is Boat Trail" />
          {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
          <SheetButton label="Decline this route" onPress={() => send('decline', { note })} disabled={isBusy} />
          <SheetButton quiet label="Back" onPress={() => setIsDeclining(false)} disabled={isBusy} />
        </>
      ) : (
        <>
          <ReviewField label="Name everyone will see" value={name} onChange={setName} maxLength={100} />
          {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
          <SheetButton label="Approve" onPress={() => send('approve', { name: name.trim() })} disabled={isBusy || name.trim().length < 3} />
          <SheetButton quiet label="Decline" onPress={() => setIsDeclining(true)} disabled={isBusy} />
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  loading: { marginTop: 40 },
  card: { padding: Spacing.card, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.surface },
  facts: { fontSize: 16, color: Colors.text, marginBottom: 16 },
  trails: { marginBottom: 16 },
  trail: { fontSize: 14, lineHeight: 21, color: Colors.text },
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 6 },
});
