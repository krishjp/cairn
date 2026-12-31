import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router, useLocalSearchParams } from 'expo-router';
import ExploreMap, { type ExploreMapHandle, type MapTrail } from '../../components/ExploreMap.web';
import { LoadError } from '../../components/LoadError';
import { LoadingBar } from '../../components/LoadingBar';
import { TileCredit } from '../../components/MapCredit';
import { MapPicker } from '../../components/MapPicker';
import { PeopleHeader, SearchField } from '../../components/People';
import { PlaceRow } from '../../components/PlaceRow';
import { TrailFacts } from '../../components/TrailFacts';
import { Colors } from '../../constants/Colors';
import { Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { usePageTitle } from '../../hooks/usePageTitle';
import { type Place, type TrailResult, useTrailSearch } from '../../hooks/useTrailSearch';
import { useIsWide } from '../../hooks/useWide';
import { FIRST_CHOICE } from '../../lib/mapChoice';
import type { Bounds } from '../../lib/trailMap';

/** The US and southern Canada, where the trails are. */
const EVERYWHERE: Bounds = [-126, 25, -60, 54];
/** How long the map has to rest before the list follows it. */
const SETTLE_MS = 300;

/** "-113.1,37.2,-112.9,37.4", as search results link here. */
function toBounds(text?: string): Bounds | null {
  const numbers = (text ?? '').split(',').map(Number);
  return numbers.length === 4 && numbers.every(Number.isFinite) ? (numbers as Bounds) : null;
}

const openTrail = (id: number) => router.push(`/route/${id}`);

/** Every trail on a map, with search for places and the popular trails wherever it is moved. */
export default function Explore() {
  const { api, user } = useAuth();
  const isWide = useIsWide();
  usePageTitle('Explore');
  const params = useLocalSearchParams<{ place?: string; bounds?: string }>();
  const [start] = useState(() => toBounds(params.bounds) ?? EVERYWHERE);
  const map = useRef<ExploreMapHandle>(null);
  const search = useTrailSearch({ withPlaces: true });
  const [view, setView] = useState<Bounds | null>(null);
  const [inView, setInView] = useState<{ total: number; trails: TrailResult[] } | null>(null);
  const [hasError, setHasError] = useState(false);
  const [tries, setTries] = useState(0);
  const [hasNoMap, setHasNoMap] = useState(false);
  const [picked, setPicked] = useState<MapTrail[]>([]);
  const [hovered, setHovered] = useState<number | null>(null);
  const [choice, setChoice] = useState(FIRST_CHOICE);
  const [imports, setImports] = useState<Bounds[]>([]);
  const wantsImports = !!user?.isAdmin && choice.showsImports;
  // Someone who is no longer an admin couldn't turn them off
  const shown = useMemo(() => ({ ...choice, showsImports: wantsImports }), [choice, wantsImports]);
  useEffect(() => {
    if (!wantsImports) return;
    let isCurrent = true;
    api('/admin/imported-areas')
      .then((areas) => isCurrent && setImports(areas))
      // Turning it on again retries
      .catch(() => isCurrent && setChoice((now) => ({ ...now, showsImports: false })));
    return () => {
      isCurrent = false;
    };
  }, [api, wantsImports]);

  const load = useCallback(
    async (bounds: Bounds, isCurrent: () => boolean) => {
      const [west, south, east, north] = bounds;
      try {
        const found = await api('/routes/in-view', { query: { west: Math.max(west, -180), south: Math.max(south, -90), east: Math.min(east, 180), north: Math.min(north, 90) } });
        if (!isCurrent()) return;
        setInView(found);
        setHasError(false);
      } catch {
        if (isCurrent()) setHasError(true);
      }
    },
    [api]
  );
  useEffect(() => {
    if (!view) return;
    let isCurrent = true;
    const timer = setTimeout(() => load(view, () => isCurrent), SETTLE_MS);
    return () => {
      isCurrent = false;
      clearTimeout(timer);
    };
  }, [view, load, tries]);

  const goTo = (place: Place) => {
    search.clear();
    setPicked([]);
    map.current?.show(place.bounds);
  };

  const trailRow = (trail: TrailResult) => (
    <TouchableOpacity
      key={trail.id}
      style={styles.row}
      onPress={() => openTrail(trail.id)}
      // Shows which line on the map it is
      {...({ onMouseEnter: () => setHovered(trail.id), onMouseLeave: () => setHovered(null) } as object)}
      accessibilityRole="link"
    >
      <Text style={styles.name}>{trail.name}</Text>
      <TrailFacts trail={trail} />
      {typeof trail.rating === 'number' && <Text style={styles.facts}>{trail.rating.toFixed(2)} rating</Text>}
    </TouchableOpacity>
  );

  const isSearching = search.results.length + search.places.length > 0 || search.hasNoResults || search.hasError;
  const total = inView?.total ?? 0;

  return (
    <View style={[styles.page, isWide && styles.pageWide]}>
      <View style={[styles.panel, isWide && styles.panelWide]}>
        <PeopleHeader word="explore" compact />
        <SearchField placeholder="Search trails, parks or towns" value={search.query} onChangeText={search.search} isSearching={search.isSearching} />
        <ScrollView style={styles.list} contentContainerStyle={styles.listContent} keyboardShouldPersistTaps="handled">
          {isSearching ? (
            <>
              {search.places.map((place) => (
                <PlaceRow key={`${place.kind} ${place.name} ${place.bounds}`} place={place} onPress={() => goTo(place)} />
              ))}
              {search.results.map(trailRow)}
              {search.hasNoResults && <Text style={styles.empty}>Nothing found for "{search.query}".</Text>}
              {search.hasError && <LoadError message="Couldn't search." onRetry={() => search.search(search.query)} />}
            </>
          ) : hasError ? (
            <LoadError message="Couldn't load the trails here." onRetry={() => setTries((n) => n + 1)} />
          ) : !inView ? (
            hasNoMap ? <Text style={styles.empty}>Search for a trail to open it.</Text> : <LoadingBar style={{ marginTop: 24 }} />
          ) : total === 0 ? (
            <Text style={styles.empty}>No trails start here yet. Zoom out or search for a place.</Text>
          ) : (
            <>
              <Text style={styles.heading} accessibilityRole="header">Popular in view</Text>
              <Text style={styles.headingNote}>
                {total === 1 ? '1 trail starts here' : `${total.toLocaleString('en-US')} trails start here`}
              </Text>
              {inView.trails.map(trailRow)}
            </>
          )}
        </ScrollView>
      </View>

      <View style={[styles.map, !isWide && styles.mapNarrow]}>
        {hasNoMap ? (
          <Text style={styles.empty}>This browser can't show the map.</Text>
        ) : (
          <ExploreMap ref={map} bounds={start} choice={shown} imports={imports} marked={hovered ?? picked[0]?.id ?? null} onMove={setView} onPick={setPicked} onFail={() => setHasNoMap(true)} />
        )}
        {picked.length > 0 && (
          <View style={styles.card}>
            <ScrollView style={styles.cardList}>
              {picked.map((trail) => (
                <TouchableOpacity key={trail.id} style={styles.cardRow} onPress={() => openTrail(trail.id)} accessibilityRole="link">
                  <Text style={styles.name}>{trail.name}</Text>
                  <Ionicons name="chevron-forward" size={18} color={Colors.textSecondary} />
                </TouchableOpacity>
              ))}
            </ScrollView>
            <TouchableOpacity style={styles.close} onPress={() => setPicked([])} accessibilityRole="button" accessibilityLabel="Close">
              <Ionicons name="close" size={20} color={Colors.textSecondary} />
            </TouchableOpacity>
          </View>
        )}
        {!hasNoMap && <TileCredit />}
        {/* Last, to open over the rest */}
        {!hasNoMap && <MapPicker choice={choice} onChange={setChoice} isAdmin={user?.isAdmin} />}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: Colors.background, flexDirection: 'column-reverse' },
  pageWide: { flexDirection: 'row' },
  panel: { flex: 1, minHeight: 0 },
  panelWide: { flex: 0, flexBasis: 380, borderRightWidth: 1, borderRightColor: Colors.border },
  list: { flex: 1 },
  listContent: { paddingBottom: Spacing.screen },
  heading: { fontSize: 16, fontWeight: '600', color: Colors.text, paddingHorizontal: Spacing.screen, marginTop: Spacing.gap },
  headingNote: { fontSize: 13, color: Colors.textSecondary, paddingHorizontal: Spacing.screen, marginTop: 2 },
  row: { minHeight: 44, paddingHorizontal: Spacing.screen, paddingVertical: Spacing.gap, borderBottomWidth: 1, borderBottomColor: Colors.border },
  name: { flex: 1, fontSize: 16, fontWeight: '600', color: Colors.text },
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  empty: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20, paddingHorizontal: Spacing.screen, paddingVertical: Spacing.gap },
  map: { flex: 1, minWidth: 0, overflow: 'hidden' },
  mapNarrow: { flex: 0, flexBasis: '50%' },
  card: { position: 'absolute', left: 8, top: 8, width: 340, maxWidth: '75%', flexDirection: 'row', backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  cardList: { flex: 1, maxHeight: 200 },
  cardRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, paddingVertical: 10, paddingLeft: Spacing.card },
  close: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
