import React, { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { formatMile, formatMiles } from '../lib/format';
import { byPopularity, parseMile, Part, pointAt, Range, searchPoints, toMileText, toRange, TrailPoint, TrailSections } from '../lib/sections';
import { MapCredit } from './MapCredit';
import { SheetButton, sheetStyles } from './Sheet';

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
      <Text style={sheetStyles.sub}>{data.trail.name}</Text>
      {shown.map((section) => (
        <Row
          key={section.id}
          title={section.name}
          detail={formatMiles(section.length_m)}
          onPress={() => onPick({ id: section.id, name: section.name, length_m: section.length_m })}
          disabled={disabled}
        />
      ))}
      {shown.length < sections.length && (
        <Row title={`Show all ${sections.length} sections`} icon="chevron-down" onPress={() => setShowAll(true)} />
      )}
      <Row
        title="The whole trail"
        detail={formatMiles(data.trail.length_m)}
        onPress={() => onPick({ id: data.trail.id, name: data.trail.name, length_m: data.trail.length_m })}
        disabled={disabled}
      />
      <Row title="Choose start and end" icon="options-outline" onPress={onChooseRange} disabled={disabled} />
      <MapCredit />
    </View>
  );
}

type End = 'start' | 'end';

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

  const [names, setNames] = useState<Record<End, string | undefined>>({ start: initial?.start_name, end: initial?.end_name });

  const placeName = (which: End) => names[which] ?? (ends[which] === null ? undefined : pointAt(points, ends[which])?.name);
  const { start, end } = ends;
  const isSame = start !== null && end !== null && Math.abs(start - end) < 1;
  const range = start !== null && end !== null && !isSame ? toRange(start, end) : null;

  /** Named when it was picked from the places, unnamed when it was typed as a mile. */
  const pickPlace = (meters: number, name?: string) => {
    if (!picking) return;
    const next = { ...ends, [picking]: meters };
    setEnds(next);
    setNames((prev) => ({ ...prev, [picking]: name }));
    setPicking(next.start === null ? 'start' : next.end === null ? 'end' : null);
  };

  const typeMile = (which: End, text: string) => {
    setMiles((prev) => ({ ...prev, [which]: text }));
    setEnds((prev) => ({ ...prev, [which]: parseMile(text, trailLength) }));
  };
  const isOffTrail = (which: End) => miles[which].trim() !== '' && ends[which] === null;

  return (
    <View>
      <Text style={sheetStyles.sub}>
        {data.trail.name}, {formatMiles(trailLength)}
      </Text>

      {hasPoints ? (
        (['start', 'end'] as const).map((which) => {
          const value = ends[which];
          const place = placeName(which);
          const label = which === 'start' ? 'Start' : 'End';
          return (
            <TouchableOpacity
              key={which}
              style={[styles.end, picking === which && styles.endActive]}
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
        })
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
                  style={[styles.mileInput, { outlineStyle: 'none' } as any, isOffTrail(which) && styles.inputInvalid]}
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

      {picking === null || !hasPoints ? (
        <>
          {isSame && <Text style={sheetStyles.error}>The start and end are the same place.</Text>}
          {range && (
            <Text style={styles.length} aria-live="polite">
              {formatMiles(range.end_m - range.start_m)}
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
      ) : (
        <PointList
          key={picking}
          points={points}
          trailLength={trailLength}
          other={picking === 'start' ? end : start}
          label={picking}
          onPick={pickPlace}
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
  const mile = parseMile(query, trailLength);
  const lengthTo = (meters: number) => {
    const length = other === null ? 0 : Math.abs(meters - other);
    return length >= 1 ? formatMiles(length) : undefined;
  };
  const matches = searchPoints(points, query);
  return (
    <View>
      <View style={styles.search}>
        <Ionicons name="search-outline" size={20} color={Colors.textSecondary} />
        <TextInput
          style={[styles.searchInput, { outlineStyle: 'none' } as any]}
          placeholder={label === 'start' ? 'start: place or mile' : 'end: place or mile'}
          placeholderTextColor={Colors.textSecondary}
          accessibilityLabel={label === 'start' ? 'Where you started: a place or a mile' : 'Where you ended: a place or a mile'}
          value={query}
          onChangeText={setQuery}
          autoCapitalize="none"
          autoCorrect={false}
          selectionColor={Colors.primary}
        />
      </View>
      {mile !== null && <Row title={formatMile(mile)} detail={lengthTo(mile)} onPress={() => onPick(mile)} />}
      {matches.map((point) => (
        <Row
          key={point.id}
          title={point.name}
          sub={[formatMile(point.distance_m), point.kind?.replace(/_/g, ' ')].filter(Boolean).join(' • ')}
          detail={lengthTo(point.distance_m)}
          onPress={() => onPick(point.distance_m, point.name)}
        />
      ))}
      {matches.length === 0 && mile === null && <Text style={styles.empty}>No places matching "{query.trim()}"</Text>}
    </View>
  );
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
  end: { minHeight: 52, padding: 12, marginBottom: 8, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border },
  endActive: { borderColor: Colors.primary },
  endLabel: { fontSize: 11, color: Colors.primary, fontWeight: '700', textTransform: 'uppercase', marginBottom: 2 },
  endValue: { fontSize: 16, color: Colors.text },
  endEmpty: { color: Colors.textSecondary, fontStyle: 'italic' },
  length: { fontSize: 28, fontWeight: '300', color: Colors.text, textAlign: 'center', marginVertical: 12 },
  hint: { fontSize: 14, color: Colors.textSecondary, lineHeight: 20, marginBottom: 16 },
  miles: { flexDirection: 'row', gap: 12, marginBottom: 16 },
  mile: { flex: 1, minWidth: 0 },
  mileInput: { height: 48, minWidth: 0, paddingHorizontal: 12, backgroundColor: Colors.surfaceSecondary, borderWidth: 1, borderColor: Colors.border, color: Colors.text, fontSize: 16 },
  inputInvalid: { borderColor: Colors.error },
  search: { flexDirection: 'row', alignItems: 'center', backgroundColor: Colors.surfaceSecondary, paddingHorizontal: 12, height: 48, borderWidth: 1, borderColor: Colors.border, gap: 8, marginTop: 8 },
  // 16px keeps iOS Safari from zooming the page when the field is focused.
  searchInput: { flex: 1, minWidth: 0, color: Colors.text, fontSize: 16, fontWeight: '300' },
  empty: { textAlign: 'center', color: Colors.textSecondary, fontStyle: 'italic', marginVertical: 20 },
});
