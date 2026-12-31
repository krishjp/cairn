import React, { useState } from 'react';
import { Image, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import Svg, { Path, Rect } from 'react-native-svg';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { type BaseMap, IMPORTS_COLOR, type MapChoice, sampleOf } from '../lib/mapChoice';

const SIZE = 64;
const TRAIL = 'M-4 50 C14 44 14 26 30 28 S46 12 68 14';

/** Small drawings of what each choice looks like. */
const StandardSample = () => (
  <Svg width={SIZE} height={SIZE}>
    <Rect width={SIZE} height={SIZE} fill={Colors.surface} />
    <Path d="M0 0H40L26 22L0 30Z" fill="#1C2A1C" />
    <Path d="M64 34L44 46L48 64H64Z" fill="#1B2B33" />
    <Path d={TRAIL} stroke={Colors.accent} strokeWidth={2} fill="none" />
  </Svg>
);
const ImportsSample = () => (
  <Svg width={SIZE} height={SIZE}>
    <Rect width={SIZE} height={SIZE} fill={Colors.surface} />
    <Rect x={12} y={16} width={26} height={30} fill={IMPORTS_COLOR} fillOpacity={0.12} stroke={IMPORTS_COLOR} strokeWidth={2} />
    <Rect x={30} y={28} width={24} height={24} fill={IMPORTS_COLOR} fillOpacity={0.12} stroke={IMPORTS_COLOR} strokeWidth={2} />
  </Svg>
);
const ParksSample = () => (
  <Svg width={SIZE} height={SIZE}>
    <Rect width={SIZE} height={SIZE} fill={Colors.surface} />
    <Path d="M12 10H44V22H54V52H20V38H12Z" fill={Colors.primary} fillOpacity={0.35} stroke={Colors.primary} strokeWidth={1.5} />
  </Svg>
);

function Choice({ label, isOn, role, onPress, children }: { label: string; isOn: boolean; role: 'radio' | 'checkbox'; onPress: () => void; children: React.ReactNode }) {
  return (
    <TouchableOpacity style={styles.choice} onPress={onPress} accessibilityRole={role} aria-checked={isOn} accessibilityLabel={label}>
      <View style={[styles.sample, isOn && styles.sampleOn]}>{children}</View>
      <Text style={[styles.label, isOn && styles.labelOn]}>{label}</Text>
    </TouchableOpacity>
  );
}

/** The button in the corner of the map, and the panel it opens to choose what the map shows. */
export function MapPicker({ choice, onChange, isAdmin }: { choice: MapChoice; onChange: (change: (now: MapChoice) => MapChoice) => void; isAdmin?: boolean }) {
  const [isOpen, setIsOpen] = useState(false);
  const base = (value: BaseMap, label: string, sample: React.ReactNode) => (
    <Choice label={label} role="radio" isOn={choice.base === value} onPress={() => onChange((now) => ({ ...now, base: value }))}>
      {sample}
    </Choice>
  );
  if (!isOpen) {
    return (
      <TouchableOpacity style={styles.button} onPress={() => setIsOpen(true)} accessibilityRole="button" accessibilityLabel="Choose what the map shows">
        <Ionicons name="layers-outline" size={22} color={Colors.text} />
      </TouchableOpacity>
    );
  }
  return (
    <View style={styles.panel}>
      <View style={styles.top}>
        <Text style={styles.heading} accessibilityRole="header">Map type</Text>
        <TouchableOpacity style={styles.close} onPress={() => setIsOpen(false)} accessibilityRole="button" accessibilityLabel="Close">
          <Ionicons name="close" size={20} color={Colors.textSecondary} />
        </TouchableOpacity>
      </View>
      <ScrollView>
        <View style={styles.choices} accessibilityRole="radiogroup">
          {base('standard', 'Standard', <StandardSample />)}
          {base('satellite', 'Satellite', <Image source={{ uri: sampleOf('satellite') }} style={styles.photo} />)}
          {base('topo', 'Topo', <Image source={{ uri: sampleOf('topo') }} style={styles.photo} />)}
        </View>
        {choice.base !== 'standard' && <Text style={styles.note}>In detail for the United States only.</Text>}
        <Text style={[styles.heading, styles.second]} accessibilityRole="header">Map details</Text>
        <View style={styles.choices}>
          <Choice label="Parks" role="checkbox" isOn={choice.showsParks} onPress={() => onChange((now) => ({ ...now, showsParks: !now.showsParks }))}>
            <ParksSample />
          </Choice>
          {isAdmin && (
            <Choice label="Imports" role="checkbox" isOn={choice.showsImports} onPress={() => onChange((now) => ({ ...now, showsImports: !now.showsImports }))}>
              <ImportsSample />
            </Choice>
          )}
        </View>
        {isAdmin && choice.showsImports && <Text style={styles.note}>Areas we have imported. Trails that go on past the edge of a downloaded map, such as a state's, can be missing from them. Only admins see this.</Text>}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  button: { position: 'absolute', left: 8, bottom: 28, width: 44, height: 44, borderRadius: Radius.control, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
  panel: { position: 'absolute', left: 8, bottom: 28, maxHeight: '80%', width: 284, padding: 16, paddingTop: 4, backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  heading: { fontSize: 14, fontWeight: '600', color: Colors.text },
  second: { marginTop: 16, marginBottom: 12 },
  close: { width: 44, height: 44, marginRight: -16, alignItems: 'center', justifyContent: 'center' },
  choices: { flexDirection: 'row', gap: 16 },
  choice: { alignItems: 'center', gap: 6 },
  sample: { padding: 2, borderRadius: Radius.card, borderWidth: 2, borderColor: 'transparent', overflow: 'hidden' },
  sampleOn: { borderColor: Colors.primary },
  photo: { width: SIZE, height: SIZE },
  label: { fontSize: 12, color: Colors.textSecondary },
  labelOn: { color: Colors.text, fontWeight: '600' },
  note: { fontSize: 12, lineHeight: 16, color: Colors.textSecondary, marginTop: 8 },
});
