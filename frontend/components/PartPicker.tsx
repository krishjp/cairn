import React, { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { useReloadWhenBack } from '../hooks/useReloadWhenBack';
import { formatMile, formatMiles } from '../lib/format';
import { byPopularity, lineLength, parseMile, Part, pointAt, Range, searchPoints, toMileText, toRange, trailDistance, TrailPoint, TrailSections } from '../lib/sections';
import { MapCredit } from './MapCredit';
import { PartMap } from './PartMap';
import { SheetButton, sheetStyles } from './Sheet';
import { Radius } from '../constants/Layout';
import { useFocusBorder } from '../hooks/useFocusBorder';

/** Sections listed before "Show all". */
const FEW_SECTIONS = 4;

interface Props {
  trail: { id: number; name: string };
  /** 'list' offers the popular sections and the whole trail, 'range' the start and end. */
  view: 'list' | 'range';
  onChooseRange: () => void;
  /** Where the start and end begin, when adjusting a suggestion. */
  initial?: Range;
  onPick: (part: Part) => void;
  disabled?: boolean;
}

/** "Which part?" Goes inside a Sheet, which owns the title and the way back. */
export function PartPicker({ trail, view, onChooseRange, initial, onPick, disabled }: Props) {
  const { api } = useAuth();
  const [data, setData] = useState<TrailSections | null>(null);
  const [hasError, setHasError] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let isCurrent = true;
    setData(null);
    setHasError(false);
    api<TrailSections>(`/routes/${trail.id}/sections`)
      .then((result) => isCurrent && setData(result))
      .catch(() => isCurrent && setHasError(true));
    return () => {
      isCurrent = false;
    };
  }, [api, trail.id, attempt]);
  useReloadWhenBack(hasError, () => setAttempt((n) => n + 1));

  if (hasError) {
    return (
      <View>
        <Text style={sheetStyles.error}>Couldn't load the parts of this trail.</Text>
        <SheetButton label="Try again" onPress={() => setAttempt((n) => n + 1)} />
      </View>
    );
  }
  if (!data) return <ActivityIndicator color={Colors.primary} style={styles.loading} accessibilityLabel="Loading" />;

  if (view === 'range') return <RangePicker data={data} initial={initial} onPick={onPick} disabled={disabled} />;

  const sections = [...data.sections].sort(byPopularity);
  const shown = showAll ? sections : sections.slice(0, FEW_SECTIONS);
  return (
    <View>
      <Text style={sheetStyles.sub}>
        {data.trail.name}{shown.length > 0 ? '. Section lengths are one way.' : ''}
      </Text>
      {shown.map((section) => (
        <Row
          key={section.id}
          title={section.name}
          detail={formatMiles(section.length_m)}
          onPress={() => onPick({ id: section.id, name: section.name, length_m: section.length_m, is_one_way: section.is_one_way })}
          disabled={disabled}
        />
      ))}
      {shown.length < sections.length && (
        <Row title={`Show all ${sections.length} sections`} icon="chevron-down" onPress={() => setShowAll(true)} />
      )}
      <Row
        title="The whole trail"
        detail={trailDistance(data.trail) ?? undefined}
        onPress={() => onPick({ id: data.trail.id, name: data.trail.name, length_m: data.trail.length_m })}
        disabled={disabled}
      />
      <Row title="Choose start and end" icon="options-outline" onPress={onChooseRange} disabled={disabled} />
      <MapCredit />
    </View>
  );
}

type End = 'start' | 'end';

const firstMissing = ({ start, end }: Record<End, number | null>): End | null => (start === null ? 'start' : end === null ? 'end' : null);

function RangePicker({ data, initial, onPick, disabled }: { data: TrailSections; initial?: Range; onPick: (part: Part) => void; disabled?: boolean }) {
  const { points } = data;
  const trailLength = data.trail.length_m;
  const hasPoints = points.length >= 2;
  const [ends, setEnds] = useState<Record<End, number | null>>({ start: initial?.start_m ?? null, end: initial?.end_m ?? null });
  const [miles, setMiles] = useState<Record<End, string>>({
    start: initial ? toMileText(initial.start_m) : '',
    end: initial ? toMileText(initial.end_m) : '',
  });
  // The end being picked from the list of points; null once both are set
  const [picking, setPicking] = useState<End | null>(initial ? null : 'start');

  const [showMap, setShowMap] = useState(false);
  const [names, setNames] = useState<Record<End, string | undefined>>({ start: initial?.start_name, end: initial?.end_name });

  const placeName = (which: End) => names[which] ?? (ends[which] === null ? undefined : pointAt(points, ends[which])?.name);
  const { start, end } = ends;
  const isSame = start !== null && end !== null && Math.abs(start - end) < 1;
  const range = start !== null && end !== null && !isSame ? toRange(start, end) : null;

  /** Named when it was picked from the places, unnamed when it was typed as a mile. */
  const pickPlace = (which: End, meters: number, name?: string) => {
    const next = { ...ends, [which]: meters };
    setEnds(next);
    setMiles((prev) => ({ ...prev, [which]: toMileText(meters) }));
    setNames((prev) => ({ ...prev, [which]: name }));
    setPicking(firstMissing(next));
  };

  const typeMile = (which: End, text: string) => {
    setMiles((prev) => ({ ...prev, [which]: text }));
    setEnds((prev) => ({ ...prev, [which]: parseMile(text, trailLength) }));
    setNames((prev) => ({ ...prev, [which]: undefined }));
  };
  const chooseView = (map: boolean) => {
    setShowMap(map);
    // Typing miles doesn't go one end at a time, so the map starts with what's missing
    if (!hasPoints) setPicking(firstMissing(ends));
  };
  const isOffTrail = (which: End) => miles[which].trim() !== '' && ends[which] === null;
  const [focused, setFocused] = useState<End | null>(null);

  return (
    <View>
      <Text style={sheetStyles.sub}>
        {data.trail.name}, {lineLength(data.trail)}
      </Text>

      {data.line.length >= 2 && (
        <View style={styles.views}>
          {[false, true].map((map) => (
            <TouchableOpacity
              key={String(map)}
              style={[styles.view, showMap === map && styles.endActive]}
              onPress={() => chooseView(map)}
              accessibilityRole="button"
              aria-selected={showMap === map}
            >
              <Text style={[styles.viewText, showMap === map && styles.viewTextActive]}>{map ? 'Map' : hasPoints ? 'List' : 'Miles'}</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}

      {hasPoints || showMap ? (
        <View style={showMap && styles.endsBesideEachOther}>
          {(['start', 'end'] as const).map((which) => {
            const value = ends[which];
            const place = placeName(which);
            const label = which === 'start' ? 'Start' : 'End';
            return (
              <TouchableOpacity
                key={which}
                style={[styles.end, showMap && styles.endHalf, picking === which && styles.endActive]}
                onPress={() => setPicking(which)}
                accessibilityRole="button"
                accessibilityLabel={value === null ? `${label}, not chosen` : [label, place, formatMile(value)].filter(Boolean).join(', ')}
                aria-selected={picking === which}
              >
                <Text style={styles.endLabel}>{label}</Text>
                <Text style={[styles.endValue, value === null && styles.endEmpty]}>{value === null ? 'choose a place' : place ?? formatMile(value)}</Text>
                {value !== null && place && <Text style={styles.detail}>{formatMile(value)}</Text>}
              </TouchableOpacity>
            );
          })}
        </View>
      ) : (
        <>
          <Text style={styles.hint}>
            How far along the trail did you start and end? Use miles from 0 to {toMileText(trailLength)}.
          </Text>
          <View style={styles.miles}>
            {(['start', 'end'] as const).map((which) => (
              <View key={which} style={styles.mile}>
                <Text style={styles.endLabel}>{which === 'start' ? 'Start mile' : 'End mile'}</Text>
                <TextInput
                  style={[styles.mileInput, { outlineStyle: 'none' } as any, focused === which && styles.endActive, isOffTrail(which) && styles.inputInvalid]}
                  onFocus={() => setFocused(which)}
                  onBlur={() => setFocused(null)}
                  value={miles[which]}
                  onChangeText={(text) => typeMile(which, text)}
                  keyboardType="decimal-pad"
                  maxLength={6}
                  selectTextOnFocus
                  selectionColor={Colors.primary}
                  accessibilityLabel={which === 'start' ? 'Start mile' : 'End mile'}
                />
              </View>
            ))}
          </View>
          {(isOffTrail('start') || isOffTrail('end')) && (
            <Text style={sheetStyles.error}>Use a number from 0 to {toMileText(trailLength)}.</Text>
          )}
        </>
      )}

      {showMap && (
        <PartMap
          line={data.line}
          places={points}
          start={start}
          end={end}
          picking={picking}
          onPick={(meters, name) => picking && pickPlace(picking, meters, name)}
        >
          {(visible) => (
            <PlaceRows points={visible} other={picking === 'start' ? end : start} onPick={(meters, name) => picking && pickPlace(picking, meters, name)} />
          )}
        </PartMap>
      )}

      {picking === null || !hasPoints ? (
        <>
          {isSame && <Text style={sheetStyles.error}>The start and end are the same place.</Text>}
          {range && (
            <Text style={styles.length} aria-live="polite">
              {formatMiles(range.end_m - range.start_m)} one way
            </Text>
          )}
          <SheetButton
            label="Continue"
            disabled={!range || disabled}
            onPress={() => {
              if (!range) return;
              const [first, last]: End[] = range.start_m === start ? ['start', 'end'] : ['end', 'start'];
              onPick({
                ...range,
                start_name: names[first],
                end_name: names[last],
                name: `${placeName(first) ?? formatMile(range.start_m)} to ${placeName(last) ?? formatMile(range.end_m)}`,
                length_m: range.end_m - range.start_m,
              });
            }}
          />
        </>
      ) : showMap ? null : (
        <PointList
          key={picking}
          points={points}
          trailLength={trailLength}
          other={picking === 'start' ? end : start}
          label={picking}
          onPick={(meters, name) => pickPlace(picking, meters, name)}
        />
      )}
    </View>
  );
}

interface PointListProps {
  points: TrailPoint[];
  trailLength: number;
  /** The end already chosen; each row then shows how long the hike would be. */
  other: number | null;
  label: End;
  onPick: (meters: number, name?: string) => void;
}

/** The places along the trail. Typing a number also offers that mile. */
function PointList({ points, trailLength, other, label, onPick }: PointListProps) {
  const [query, setQuery] = useState('');
  const { focusStyle, focusProps } = useFocusBorder();
  const mile = parseMile(query, trailLength);
  const matches = searchPoints(points, query);
  return (
    <View>
      <View style={[styles.search, focusStyle]}>
        <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
        <TextInput
          style={[styles.searchInput, { outlineStyle: 'none' } as any]}
          placeholder={label === 'start' ? 'start: place or mile' : 'end: place or mile'}
          placeholderTextColor={Colors.textSecondary}
          accessibilityLabel={label === 'start' ? 'Where you started: a place or a mile' : 'Where you ended: a place or a mile'}
          value={query}
          onChangeText={setQuery}
          {...focusProps}
          autoCapitalize="none"
          autoCorrect={false}
          selectionColor={Colors.primary}
        />
        {query ? (
          <TouchableOpacity style={styles.clear} onPress={() => setQuery('')} accessibilityRole="button" accessibilityLabel="Clear search">
            <Ionicons name="close-circle" size={20} color={Colors.textSecondary} />
          </TouchableOpacity>
        ) : null}
      </View>
      {mile !== null && <Row title={formatMile(mile)} detail={lengthBetween(mile, other)} onPress={() => onPick(mile)} />}
      <PlaceRows points={matches} other={other} onPick={onPick} />
      {matches.length === 0 && mile === null && <Text style={styles.empty}>No places matching "{query.trim()}"</Text>}
    </View>
  );
}

const lengthBetween = (meters: number, other: number | null) => {
  const length = other === null ? 0 : Math.abs(meters - other);
  return length >= 1 ? formatMiles(length) : undefined;
};

function PlaceRows({ points, other, onPick }: Pick<PointListProps, 'points' | 'other' | 'onPick'>) {
  return points.map((point) => (
    <Row
      key={point.id}
      title={point.name}
      sub={[formatMile(point.distance_m), point.kind?.replace(/_/g, ' ')].filter(Boolean).join(' • ')}
      detail={lengthBetween(point.distance_m, other)}
      onPress={() => onPick(point.distance_m, point.name)}
    />
  ));
}

interface RowProps {
  title: string;
  sub?: string;
  detail?: string;
  icon?: React.ComponentProps<typeof Ionicons>['name'];
  onPress: () => void;
  disabled?: boolean;
}

function Row({ title, sub, detail, icon = 'chevron-forward', onPress, disabled }: RowProps) {
  return (
    <TouchableOpacity style={styles.row} onPress={onPress} disabled={disabled} accessibilityRole="button">
      <View style={styles.rowText}>
        <Text style={styles.rowTitle}>{title}</Text>
        {sub ? <Text style={styles.detail}>{sub}</Text> : null}
      </View>
      {detail ? <Text style={styles.detail}>{detail}</Text> : null}
      <Ionicons name={icon} size={18} color={Colors.primary} />
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  loading: { marginVertical: 32 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 52, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: Colors.border },
  rowText: { flex: 1, minWidth: 0 },
  rowTitle: { fontSize: 16, color: Colors.text },
  detail: { fontSize: 13, color: Colors.textSecondary },
  views: { flexDirection: 'row', gap: 8, marginBottom: 8 },
  view: { flex: 1, minHeight: 44, borderRadius: Radius.control, justifyContent: 'center', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  viewText: { fontSize: 14, color: Colors.textSecondary },
  viewTextActive: { color: Colors.text, fontWeight: '700' },
  end: { minHeight: 52, padding: 12, borderRadius: Radius.control, marginBottom: 8, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  // Leaves room for the map, the length and the button on one screen
  endsBesideEachOther: { flexDirection: 'row', gap: 8 },
  endHalf: { flex: 1, minWidth: 0 },
  endActive: { borderColor: Colors.primary },
  endLabel: { fontSize: 11, color: Colors.primary, fontWeight: '700', textTransform: 'uppercase', marginBottom: 2 },
  endValue: { fontSize: 16, color: Colors.text },
  endEmpty: { color: Colors.textSecondary, fontStyle: 'italic' },
  length: { fontSize: 28, fontWeight: '300', color: Colors.text, textAlign: 'center', marginVertical: 12 },
  hint: { fontSize: 14, color: Colors.textSecondary, lineHeight: 20, marginBottom: 16 },
  miles: { flexDirection: 'row', gap: 12, marginBottom: 16 },
  mile: { flex: 1, minWidth: 0 },
  mileInput: { height: 48, borderRadius: Radius.control, minWidth: 0, paddingHorizontal: 12, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, color: Colors.text, fontSize: 16 },
  inputInvalid: { borderColor: Colors.error },
  search: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control, gap: 8, marginTop: 8 },
  // 16px keeps iOS Safari from zooming the page when the field is focused.
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  clear: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -8 },
  empty: { textAlign: 'center', color: Colors.textSecondary, fontStyle: 'italic', marginVertical: 20 },
});
