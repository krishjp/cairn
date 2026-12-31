import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Keyboard, Platform, ScrollView, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View, type TextInput } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router, useLocalSearchParams } from 'expo-router';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import ExploreMap from '../../../components/ExploreMap';
import { LoadError } from '../../../components/LoadError';
import { LoadingBar } from '../../../components/LoadingBar';
import { LogHikeSheet } from '../../../components/LogHikeSheet';
import { TileCredit } from '../../../components/MapCredit';
import { MapPicker } from '../../../components/MapPicker';
import { PeopleHeader, SearchField } from '../../../components/People';
import { PlaceRow } from '../../../components/PlaceRow';
import { EXPLORE_PANEL } from '../../../components/TabBar';
import { ACTIONS_HEIGHT } from '../../../components/TrailActions';
import { TrailFacts } from '../../../components/TrailFacts';
import { Colors } from '../../../constants/Colors';
import { BUTTON_TEXT, DISMISS_KEYBOARD, Radius, Spacing } from '../../../constants/Layout';
import { useAuth } from '../../../context/AuthContext';
import { usePageTitle } from '../../../hooks/usePageTitle';
import { MIN_QUERY_LENGTH, type Place, type TrailResult, useTrailSearch } from '../../../hooks/useTrailSearch';
import { useIsWide } from '../../../hooks/useWide';
import { type ExploreMapHandle, type MapPin, type MapTrail, TRAILS_FROM } from '../../../lib/exploreStyle';
import { FIRST_CHOICE } from '../../../lib/mapChoice';
import { readCached, writeCached } from '../../../lib/pageCache';
import { RECENT_SEARCHES, withSearch } from '../../../lib/recentSearches';
import { areaNearMe } from '../../../lib/nearMe';
import { boundsAround, closestResults, type Bounds } from '../../../lib/trailMap';

/** The US and southern Canada, where the trails are. */
const EVERYWHERE: Bounds = [-126, 25, -60, 54];
/** How long the map has to rest before the list follows it, and the typing before the map does. */
const SETTLE_MS = 300;
/** How long the map waits to open where the user is. After that it opens wide, and moves there. */
const WHEREABOUTS_MS = 1000;
/** The best results, for the map to show. The last ones are often only a little alike. */
const SHOWN_AT_ONCE = 8;
/** A place wider than this, in degrees, such as a big state, leaves the map too far out for its trails. */
const WIDE_PLACE = 6;
/** Of a phone's height. */
const MAP_SHARE = 0.4;

/** "-113.1,37.2,-112.9,37.4", as search results link here. */
function toBounds(text?: string): Bounds | null {
  const numbers = (text ?? '').split(',').map(Number);
  return numbers.length === 4 && numbers.every(Number.isFinite) ? (numbers as Bounds) : null;
}

const openTrail = (id: number) => router.push(`/route/${id}`);

/** Every trail on a map, with search for trails and places, and the popular trails wherever it is moved. */
export default function Explore() {
  const { api, user } = useAuth();
  const isWide = useIsWide();
  usePageTitle('Explore');
  const params = useLocalSearchParams<{ place?: string; bounds?: string; search?: string }>();
  const insets = useSafeAreaInsets();
  const { height } = useWindowDimensions();
  const [start, setStart] = useState(() => toBounds(params.bounds));
  const map = useRef<ExploreMapHandle>(null);
  const search = useTrailSearch({ withPlaces: true });
  const field = useRef<TextInput>(null);
  // Home links here with ?search=1, also when this page is open already
  useEffect(() => {
    if (params.search !== '1') return;
    // Once the page is on the screen, or the keyboard stays away
    const timer = setTimeout(() => {
      field.current?.focus();
      router.setParams({ search: undefined });
    }, SETTLE_MS);
    return () => clearTimeout(timer);
  }, [params.search]);
  const [view, setView] = useState<Bounds | null>(null);
  /** Too far out for trails, so none are asked for. */
  const [isFar, setIsFar] = useState(!params.bounds);
  const [inView, setInView] = useState<{ total: number; trails: TrailResult[] } | null>(null);
  const [hasError, setHasError] = useState(false);
  const [tries, setTries] = useState(0);
  const [hasNoMap, setHasNoMap] = useState(false);
  const [picked, setPicked] = useState<MapTrail[]>([]);
  const [logging, setLogging] = useState<TrailResult | null>(null);
  const [recent, setRecent] = useState(() => readCached<string[]>(RECENT_SEARCHES, user?.id) ?? []);
  const [isTyping, setIsTyping] = useState(false);
  // On a phone the keyboard leaves no room for both, so the results have it
  const hidesMap = Platform.OS !== 'web' && isTyping;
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
  const moved = (bounds: Bounds, zoom: number) => {
    const isNowFar = zoom < TRAILS_FROM;
    setIsFar(isNowFar);
    setView(isNowFar ? null : bounds);
    if (!isNowFar) return;
    // Or they would show for a moment when zooming in elsewhere
    setInView(null);
    setHasError(false);
  };
  /** They moved the map, or found something on it, so it stays there. */
  const hasChosen = useRef(false);
  /** The move to new results, unless they choose a view before it. */
  const toResults = useRef<ReturnType<typeof setTimeout>>(undefined);
  const choose = () => {
    clearTimeout(toResults.current);
    hasChosen.current = true;
  };
  const show = (bounds: Bounds, underCard?: boolean) => {
    choose();
    if (map.current) map.current.show(bounds, underCard);
    // Not on the page yet, so it opens there
    else setStart((now) => now ?? bounds);
  };
  useEffect(() => {
    if (start) return;
    let isCurrent = true;
    const openAt = (bounds: Bounds) => setStart((now) => now ?? bounds);
    const timer = setTimeout(() => openAt(EVERYWHERE), WHEREABOUTS_MS);
    areaNearMe().then((area) => {
      if (!isCurrent) return;
      clearTimeout(timer);
      openAt(area ?? EVERYWHERE);
      if (area && !hasChosen.current) map.current?.show(area);
    });
    return () => {
      isCurrent = false;
      clearTimeout(timer);
    };
  }, []);
  const { results } = search;
  const isSearching = results.length + search.places.length > 0 || search.hasNoResults || search.hasError;
  useEffect(() => {
    // Results have the list
    if (!view || isSearching) return;
    let isCurrent = true;
    const timer = setTimeout(() => load(view, () => isCurrent), SETTLE_MS);
    return () => {
      isCurrent = false;
      clearTimeout(timer);
    };
  }, [view, load, tries, isSearching]);

  const pins = useMemo<MapPin[]>(() => results.flatMap(({ id, name, start: at }) => (at ? [{ id, name, at }] : [])), [results]);
  useEffect(() => {
    setPicked([]);
    const shown = closestResults(results, search.query).slice(0, SHOWN_AT_ONCE);
    const starts = shown.flatMap((trail) => (trail.start ? [trail.start] : []));
    if (!starts.length) return;
    const bounds = (shown.length === 1 && shown[0].bounds) || boundsAround(starts);
    toResults.current = setTimeout(() => show(bounds), SETTLE_MS);
    return () => clearTimeout(toResults.current);
  }, [results]);

  /** Done typing: worth offering again. */
  const keepSearch = () => {
    // Or iOS focuses the field again on the way back
    Keyboard.dismiss();
    if (search.query.trim().length < MIN_QUERY_LENGTH) return;
    const next = withSearch(recent, search.query);
    setRecent(next);
    writeCached(RECENT_SEARCHES, user?.id, next);
  };
  const searchAgain = (query: string) => {
    Keyboard.dismiss();
    search.search(query);
  };
  const open = (id: number) => {
    keepSearch();
    openTrail(id);
  };
  const showOnMap = (trail: TrailResult) => {
    keepSearch();
    setPicked([trail]);
    if (trail.bounds) show(trail.bounds, true);
  };

  const goTo = (place: Place) => {
    keepSearch();
    const [west, south, east, north] = place.bounds;
    // Its trails are the results, which stay
    if (Math.max(east - west, north - south) < WIDE_PLACE) search.clear();
    setPicked([]);
    show(place.bounds);
  };

  const trailRow = (trail: TrailResult) => (
    <View
      key={trail.id}
      style={[styles.row, picked[0]?.id === trail.id && styles.rowPicked]}
      // Shows which line on the map it is
      {...({ onMouseEnter: () => setHovered(trail.id), onMouseLeave: () => setHovered(null) } as object)}
    >
      <TouchableOpacity style={styles.rowLink} onPress={() => open(trail.id)} accessibilityRole="link">
        <Text style={styles.name}>{trail.name}</Text>
        <TrailFacts trail={trail} />
        {typeof trail.rating === 'number' && <Text style={styles.facts}>{trail.rating.toFixed(2)} rating</Text>}
      </TouchableOpacity>
      {!hasNoMap && trail.bounds && (
        <TouchableOpacity style={styles.locate} onPress={() => showOnMap(trail)} accessibilityRole="button" accessibilityLabel={`Show ${trail.name} on the map`}>
          <Ionicons name="location-outline" size={22} color={picked[0]?.id === trail.id ? Colors.primary : Colors.textSecondary} />
        </TouchableOpacity>
      )}
      <TouchableOpacity
        style={styles.log}
        onPress={() => {
          keepSearch();
          setLogging(trail);
        }}
        accessibilityRole="button"
        accessibilityLabel={`I hiked ${trail.name}`}
      >
        <Text style={styles.logText}>I hiked this</Text>
      </TouchableOpacity>
    </View>
  );

  const known = new Map([...(inView?.trails ?? []), ...results].map((trail) => [trail.id, trail]));
  const typed = search.query.trim().length;
  const mapHeight = Math.round(height * MAP_SHARE);
  const total = inView?.total ?? 0;

  // Beside the map on a wide window, and over it on a phone
  const header = (
    <React.Fragment key="header">
      <PeopleHeader word="explore" compact isTab />
      <SearchField
        ref={field}
        placeholder="Search trails, parks or towns"
        value={search.query}
        onChangeText={search.search}
        isSearching={search.isSearching}
        onFocus={() => setIsTyping(true)}
        onBlur={() => setIsTyping(false)}
        onSubmitEditing={keepSearch}
        returnKeyType="search"
        compact
      />
    </React.Fragment>
  );

  const panel = (
    <View key="panel" style={[styles.panel, isWide && styles.panelWide]}>
      {isWide && header}
      <ScrollView
        style={styles.list}
        contentContainerStyle={[styles.listContent, { paddingBottom: insets.bottom + ACTIONS_HEIGHT + Spacing.gap }]}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode={DISMISS_KEYBOARD}
        automaticallyAdjustKeyboardInsets
      >
        {typed > 0 && typed < MIN_QUERY_LENGTH && <Text style={styles.empty}>Keep typing: {MIN_QUERY_LENGTH} letters or more.</Text>}
        {(isTyping || isFar) && !typed && recent.length > 0 && (
          <>
            <Text style={styles.heading} accessibilityRole="header">Recent searches</Text>
            {recent.map((query) => (
              <TouchableOpacity key={query} style={styles.recent} onPress={() => searchAgain(query)} accessibilityRole="button" accessibilityLabel={`Search ${query}`}>
                <Ionicons name="time-outline" size={18} color={Colors.textSecondary} />
                <Text style={styles.recentText}>{query}</Text>
              </TouchableOpacity>
            ))}
          </>
        )}
        {isSearching ? (
          <>
            {search.places.map((place) => (
              <PlaceRow key={`${place.kind} ${place.name} ${place.bounds}`} place={place} onPress={() => goTo(place)} />
            ))}
            {search.results.map(trailRow)}
            {search.hasNoResults && <Text style={styles.empty}>Nothing found for "{search.query}". Try fewer words, or the park or town it is near.</Text>}
            {search.hasError && <LoadError message="Couldn't search." onRetry={() => search.search(search.query)} />}
          </>
        ) : !start ? null : isFar && !hasNoMap ? (
          <Text style={styles.empty}>Zoom in on the map to see the trails there, or search for a trail, park or town.</Text>
        ) : hasError ? (
          <LoadError message="Couldn't load the trails here." onRetry={() => setTries((n) => n + 1)} />
        ) : !inView ? (
          hasNoMap ? <Text style={styles.empty}>Search for a trail to open it.</Text> : <LoadingBar style={{ marginTop: 24 }} />
        ) : total === 0 ? (
          <Text style={styles.empty}>No trails start here yet. Move the map or search for a place.</Text>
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
  );
  // Kept at its size while it is hidden, so that it can still move to the results
  const mapBox = (
    <View
      key="map"
      style={isWide ? styles.map : { height: hidesMap ? 0 : mapHeight, overflow: 'hidden' }}
      accessibilityElementsHidden={hidesMap}
      importantForAccessibility={hidesMap ? 'no-hide-descendants' : 'auto'}
      onTouchStart={choose}
      {...({ onMouseDown: choose, onWheel: choose, onKeyDown: ({ key }: { key: string }) => key !== 'Tab' && choose() } as object)}
    >
      <View style={isWide ? styles.map : { height: mapHeight }}>
        {hasNoMap ? (
          <Text style={styles.empty}>The map can't be shown here.</Text>
        ) : !start ? null : (
          <ExploreMap ref={map} bounds={start} choice={shown} imports={imports} pins={pins} marked={hovered ?? picked[0]?.id ?? null} onMove={moved} onPick={setPicked} onFail={() => setHasNoMap(true)} />
        )}
        {picked.length > 0 && (
          <View style={styles.card}>
            <ScrollView style={styles.cardList}>
              {picked.map((trail) => (
                <TouchableOpacity key={trail.id} style={styles.cardRow} onPress={() => open(trail.id)} accessibilityRole="link">
                  <View style={styles.cardWords}>
                    <Text style={styles.name}>{trail.name}</Text>
                    {known.has(trail.id) && <TrailFacts trail={known.get(trail.id)!} />}
                  </View>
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

  return (
    <SafeAreaView style={[styles.page, isWide && styles.pageWide]} edges={['top', 'left', 'right']}>
      {/* By key, so that the map stays when a window is made narrower */}
      {isWide ? [panel, mapBox] : [header, mapBox, panel]}
      <LogHikeSheet trail={logging} onClose={() => setLogging(null)} />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: Colors.background, flexDirection: 'column' },
  pageWide: { flexDirection: 'row' },
  panel: { flex: 1, minHeight: 0 },
  panelWide: { flex: 0, flexBasis: EXPLORE_PANEL, borderRightWidth: 1, borderRightColor: Colors.border },
  list: { flex: 1 },
  listContent: { flexGrow: 1 },
  heading: { fontSize: 16, fontWeight: '600', color: Colors.text, paddingHorizontal: Spacing.screen, marginTop: Spacing.gap },
  headingNote: { fontSize: 13, color: Colors.textSecondary, paddingHorizontal: Spacing.screen, marginTop: 2 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 44, paddingHorizontal: Spacing.screen, paddingVertical: Spacing.gap, borderBottomWidth: 1, borderBottomColor: Colors.border },
  rowPicked: { backgroundColor: Colors.surfaceSecondary },
  rowLink: { flex: 1, minWidth: 0, minHeight: 44, justifyContent: 'center' },
  locate: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  log: { minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', paddingHorizontal: 12, borderWidth: 1, borderColor: Colors.primary },
  logText: { ...BUTTON_TEXT, color: Colors.primary },
  recent: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 44, paddingHorizontal: Spacing.screen },
  recentText: { flex: 1, fontSize: 16, color: Colors.text },
  name: { fontSize: 16, fontWeight: '600', color: Colors.text },
  facts: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  empty: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20, paddingHorizontal: Spacing.screen, paddingVertical: Spacing.gap },
  map: { flex: 1, minWidth: 0, overflow: 'hidden' },
  card: { position: 'absolute', left: 8, top: 8, width: 340, maxWidth: '75%', flexDirection: 'row', backgroundColor: Colors.surface, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  cardList: { flex: 1, maxHeight: 200 },
  cardWords: { flex: 1, minWidth: 0 },
  cardRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, paddingVertical: 10, paddingLeft: Spacing.card },
  close: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
