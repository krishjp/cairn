import React, { forwardRef, useContext } from 'react';
import { Platform, ScrollView, type ScrollViewProps, StyleSheet, useWindowDimensions, View } from 'react-native';
import { ColumnWidth } from './Screen';

/**
 * A page's own scroll. In a browser wider than the page's column it reaches both edges of the
 * window, so that it scrolls from anywhere and its bar sits at the edge. The content stays in
 * the column. On a phone it is a plain ScrollView.
 */
export const PageScroll = forwardRef<ScrollView, ScrollViewProps>(function PageScroll(props, ref) {
  const column = useContext(ColumnWidth);
  const { width } = useWindowDimensions();
  if (Platform.OS !== 'web') return <ScrollView ref={ref} {...props} />;

  // A browser has no pull to refresh, and its empty wrapper would take the style a second time
  const { children, contentContainerStyle, style, refreshControl: _, ...rest } = props;
  const beside = Math.max((width - column) / 2, 0);
  return (
    <ScrollView
      ref={ref}
      {...rest}
      style={[style, { marginHorizontal: -beside }]}
      contentContainerStyle={styles.across}
      showsVerticalScrollIndicator
      {...MARK}
    >
      <View style={[{ width: '100%', maxWidth: column }, contentContainerStyle]}>{children}</View>
    </ScrollView>
  );
});

/** Draws the bar: see public/index.html. Only the web has dataSet, so the types don't. */
const MARK = { dataSet: { pageScroll: 'true' } } as object;

const styles = StyleSheet.create({ across: { flexGrow: 1, alignItems: 'center' } });
