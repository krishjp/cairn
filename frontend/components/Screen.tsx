import React from 'react';
import { StyleSheet, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { Edge, SafeAreaView } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';

/** Widest the content column gets on tablets and desktop. */
export const MAX_CONTENT_WIDTH = 760;

/**
 * For screens that scroll: the content runs under the home indicator instead of being cut off above it,
 * so the scrolled content needs `insets.bottom` of padding.
 */
export const SCROLL_EDGES: Edge[] = ['top', 'left', 'right'];

/** Full-height page: respects notches and system bars, and centers content on wide screens. */
export function Screen({ children, edges }: { children: React.ReactNode; edges?: Edge[] }) {
  return (
    <View style={styles.page}>
      {/* Light from above, so a page isn't one flat black */}
      <LinearGradient colors={[Colors.backgroundGlow, Colors.background]} style={styles.glow} pointerEvents="none" />
      <SafeAreaView style={styles.safeArea} edges={edges}>
        <View style={styles.column}>{children}</View>
      </SafeAreaView>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: Colors.background },
  glow: { position: 'absolute', top: 0, left: 0, right: 0, height: 360 },
  safeArea: { flex: 1 },
  column: { flex: 1, width: '100%', maxWidth: MAX_CONTENT_WIDTH, alignSelf: 'center' },
});
