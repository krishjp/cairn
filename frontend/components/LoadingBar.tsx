import React, { useEffect, useRef } from 'react';
import { Animated, Easing, StyleProp, StyleSheet, View, ViewStyle } from 'react-native';
import { Colors } from '../constants/Colors';

const WIDTH = 160;
/** Pages that load faster than this don't flash a bar. */
const SHOW_AFTER_MS = 250;

interface Props {
  /** From 0 to 1. Without it, the bar keeps moving until it is taken away. */
  progress?: Animated.Value;
  style?: StyleProp<ViewStyle>;
}

/** A thin line for a page that is loading. */
export function LoadingBar({ progress, style }: Props) {
  const moving = useRef(new Animated.Value(0)).current;
  const opacity = useRef(new Animated.Value(progress ? 1 : 0)).current;

  useEffect(() => {
    if (progress) return;
    const loop = Animated.loop(
      Animated.timing(moving, { toValue: 1, duration: 1200, easing: Easing.inOut(Easing.ease), useNativeDriver: true })
    );
    const show = Animated.timing(opacity, { toValue: 1, duration: 200, delay: SHOW_AFTER_MS, useNativeDriver: true });
    loop.start();
    show.start();
    return () => {
      loop.stop();
      show.stop();
    };
  }, [progress, moving, opacity]);

  const translateX = progress
    ? progress.interpolate({ inputRange: [0, 1], outputRange: [-WIDTH, 0] })
    : moving.interpolate({ inputRange: [0, 1], outputRange: [-WIDTH / 2, WIDTH] });
  return (
    <Animated.View style={[styles.bar, { opacity }, style]} accessible accessibilityRole="progressbar" accessibilityLabel="Loading">
      <View style={styles.track}>
        <Animated.View style={[styles.fill, { width: progress ? WIDTH : WIDTH / 2, transform: [{ translateX }] }]} />
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  bar: { alignSelf: 'center' },
  track: { width: WIDTH, height: 3, borderRadius: 2, overflow: 'hidden', backgroundColor: Colors.border },
  fill: { height: 3, borderRadius: 2, backgroundColor: Colors.primary },
});
