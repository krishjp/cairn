import React, { useEffect, useRef, useState } from 'react';
import { Animated, Platform, type StyleProp, StyleSheet, Text, TouchableOpacity, View, type ViewStyle } from 'react-native';
import { Colors } from '../constants/Colors';
import { HEADING_SCALE, Radius } from '../constants/Layout';
import { useReduceMotion } from '../hooks/useSoftSwitch';

interface Props<T extends string> {
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  style?: StyleProp<ViewStyle>;
}

const INSET = 3;

/** Picks between views, with a highlight that slides to the choice, like iOS's own. */
export function SegmentedControl<T extends string>({ options, value, onChange, style }: Props<T>) {
  const index = options.findIndex((option) => option.value === value);
  const [width, setWidth] = useState(0);
  const position = useRef(new Animated.Value(index)).current;
  const isStill = useReduceMotion();
  const segment = Math.max(0, width - INSET * 2 - 2) / options.length;

  useEffect(() => {
    if (isStill) return position.setValue(index);
    Animated.spring(position, { toValue: index, stiffness: 300, damping: 30, mass: 1, overshootClamping: true, useNativeDriver: Platform.OS !== 'web' }).start();
  }, [index, isStill, position]);

  return (
    <View style={[styles.track, style]} accessibilityRole="tablist" onLayout={(event) => setWidth(event.nativeEvent.layout.width)}>
      {segment > 0 && <Animated.View style={[styles.thumb, { width: segment, transform: [{ translateX: Animated.multiply(position, segment) }] }]} />}
      {options.map((option) => (
        <TouchableOpacity
          key={option.value}
          style={styles.segment}
          onPress={() => onChange(option.value)}
          activeOpacity={0.6}
          accessibilityRole="tab"
          aria-selected={option.value === value}
        >
          <Text style={[styles.label, option.value === value && styles.labelActive]} maxFontSizeMultiplier={HEADING_SCALE} numberOfLines={1} adjustsFontSizeToFit>
            {option.label}
          </Text>
        </TouchableOpacity>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  track: { flexDirection: 'row', marginBottom: 24, backgroundColor: Colors.surfaceSecondary, padding: INSET, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card },
  thumb: { position: 'absolute', top: INSET, bottom: INSET, left: INSET, borderRadius: Radius.control, backgroundColor: Colors.background, elevation: 2 },
  segment: { flex: 1, minHeight: 44, justifyContent: 'center', alignItems: 'center', paddingHorizontal: 6 },
  label: { fontSize: 14, color: Colors.textSecondary, fontWeight: '600' },
  labelActive: { color: Colors.text },
});
