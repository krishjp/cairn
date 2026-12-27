import React from 'react';
import { StyleSheet, View } from 'react-native';
import { Edge, SafeAreaView } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';

/** Widest the content column gets on tablets and desktop. */
export const MAX_CONTENT_WIDTH = 760;

/** Widest it gets for pages made to be looked through: the feed, trails, hikes and profiles. */
export const WIDE_CONTENT_WIDTH = 1200;

/**
 * For screens that scroll: the content runs under the home indicator instead of being cut off above it,
 * so the scrolled content needs `insets.bottom` of padding.
 */
export const SCROLL_EDGES: Edge[] = ['top', 'left', 'right'];

/** Full-height page: respects notches and system bars, and centers content on wide screens. */
export function Screen({ children, edges, wide }: { children: React.ReactNode; edges?: Edge[]; wide?: boolean }) {
  return (
    <View style={styles.page}>
      <SafeAreaView style={styles.safeArea} edges={edges}>
        <View style={[styles.column, wide && { maxWidth: WIDE_CONTENT_WIDTH }]}>{children}</View>
      </SafeAreaView>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: Colors.background },
  safeArea: { flex: 1 },
  column: { flex: 1, width: '100%', maxWidth: MAX_CONTENT_WIDTH, alignSelf: 'center' },
});
