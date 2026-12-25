import React from 'react';
import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors, ROUTE_COLORS } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { formatMiles } from '../lib/format';
import type { LinePoint } from '../lib/trailMap';
import { LineMap } from './LineMap';

export interface LineOption {
  title: string;
  detail: string;
  length_m: number;
  line: LinePoint[];
  /** Metres of the line that only this option has: the way there. */
  way_m?: number;
}

interface Props {
  label: string;
  options: LineOption[];
  /** The one shown on the map. */
  chosen: number;
  /** For picking several: all that are picked. */
  picked?: number[];
  onChoose: (index: number) => void;
  disabled: boolean;
}

const colorOf = (i: number) => ROUTE_COLORS[i % ROUTE_COLORS.length];

/** Lines a trail could have, to pick one, with a map of the chosen one. */
export function LineChoice({ label, options, chosen, picked, onChoose, disabled }: Props) {
  // Each picked way, in the colour of its tick
  const routes = picked?.flatMap((i) => {
    const { line, way_m } = options[i];
    return way_m === undefined ? [] : [{ line, own: way_m, color: colorOf(i) }];
  });

  return (
    <>
      {/* The map only finds its area once */}
      <LineMap key={routes?.length ? [...picked!].sort().join() : chosen} line={options[chosen].line} routes={routes?.length ? routes : undefined} />
      <Text style={styles.label}>{label}</Text>
      <View accessibilityRole={picked ? undefined : 'radiogroup'} accessibilityLabel={label} style={styles.options}>
        {options.map((option, i) => {
          const isChosen = picked ? picked.includes(i) : i === chosen;
          return (
            <TouchableOpacity
              key={i}
              style={[styles.option, isChosen && styles.optionChosen, isChosen && picked && option.way_m !== undefined && { borderColor: colorOf(i) }]}
              onPress={() => onChoose(i)}
              disabled={disabled}
              accessibilityRole={picked ? 'checkbox' : 'radio'}
              accessibilityState={{ checked: isChosen }}
              aria-checked={isChosen}
            >
              {picked && <Ionicons name={isChosen ? 'checkbox' : 'square-outline'} size={20} color={!isChosen ? Colors.textSecondary : option.way_m === undefined ? Colors.primary : colorOf(i)} />}
              <View style={styles.optionText}>
                <Text style={styles.optionTitle}>{option.title}</Text>
                <Text style={styles.optionDetail}>{option.detail}</Text>
              </View>
              <Text style={styles.optionLength}>{formatMiles(option.length_m)}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 8 },
  options: { gap: 8, marginBottom: 16 },
  option: { minHeight: 56, paddingHorizontal: 12, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', gap: 12, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.control },
  optionChosen: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  optionText: { flex: 1, minWidth: 0 },
  optionTitle: { fontSize: 15, fontWeight: '600', color: Colors.text },
  optionDetail: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  optionLength: { fontSize: 15, color: Colors.text },
});
