import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Animated, Easing, Platform } from 'react-native';

const useNativeDriver = Platform.OS !== 'web';

/** Whether the person has asked their phone for less movement. */
export function useReduceMotion(): boolean {
  const [isReduced, setIsReduced] = useState(false);
  useEffect(() => {
    AccessibilityInfo.isReduceMotionEnabled().then(setIsReduced, () => {});
    const subscription = AccessibilityInfo.addEventListener('reduceMotionChanged', setIsReduced);
    return () => subscription.remove();
  }, []);
  return isReduced;
}

/** An opacity that fades what has just replaced something else in. Fading is fine with less movement. */
export function useFadeIn(key: string): Animated.Value {
  const opacity = useRef(new Animated.Value(1)).current;
  const shown = useRef(key);
  // Before the new content is drawn, so that it never flashes at full strength
  useLayoutEffect(() => {
    if (shown.current === key) return;
    shown.current = key;
    opacity.setValue(0);
    Animated.timing(opacity, { toValue: 1, duration: 260, easing: Easing.out(Easing.quad), useNativeDriver }).start();
  }, [key, opacity]);
  return opacity;
}
