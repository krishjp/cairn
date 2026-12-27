import React, { useEffect, useRef, useState } from 'react';
import { Platform, ScrollView, StyleSheet, TouchableOpacity, View } from 'react-native';
import { KeptImage } from './KeptImage';
import type { Photo } from './PhotoViewer';

interface Props {
  photos: Photo[];
  name: string;
  height: number;
  index: number;
  onChange: (index: number) => void;
  onOpen: () => void;
  /** How far up the dots sit. The default clears a page drawn over the photo's foot. */
  dotsAt?: number;
  /** Shows the small copies, where the pictures aren't the width of the page. */
  small?: boolean;
}

/** A trail's photos, trimmed to fill the top of its page. Swipe between them; tap to see one whole. */
export function PhotoHeader({ photos, name, height, index, onChange, onOpen, dotsAt = 36, small }: Props) {
  const [width, setWidth] = useState(0);
  const pages = useRef<ScrollView>(null);
  // Kept here while a finger is moving, so that the whole page isn't drawn again mid-swipe
  const [shown, setShown] = useState(index);
  // The one the scroll itself came to rest on, which needs no moving to
  const settled = useRef(index);
  const laidOut = useRef(0);
  // Follows the one left showing in the viewer. Never moves a scroll the finger is driving
  useEffect(() => {
    if (index === settled.current && width === laidOut.current) return;
    settled.current = index;
    laidOut.current = width;
    setShown(index);
    pages.current?.scrollTo({ x: index * width, animated: false });
  }, [index, width]);

  const pageAt = (x: number) => Math.min(Math.max(Math.round(x / width), 0), photos.length - 1);
  const settle = (next: number) => {
    settled.current = next;
    if (next !== index) onChange(next);
  };

  return (
    <View style={{ height }} onLayout={(event) => setWidth(event.nativeEvent.layout.width)}>
      <ScrollView
        ref={pages}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        scrollEventThrottle={16}
        onScroll={(event) => {
          if (!width) return;
          const next = pageAt(event.nativeEvent.contentOffset.x);
          if (next !== shown) setShown(next);
          // Browsers don't say when a scroll comes to rest
          if (Platform.OS === 'web') settle(next);
        }}
        onMomentumScrollEnd={(event) => width && settle(pageAt(event.nativeEvent.contentOffset.x))}
      >
        {photos.map((photo, at) => (
          <TouchableOpacity key={photo.url} activeOpacity={0.9} onPress={onOpen} accessibilityRole="imagebutton" accessibilityLabel={`Photo of ${name}. Show it whole`}>
            {/* A decoded photo is large: only the one showing and its neighbours are held */}
            {Math.abs(at - shown) <= 1 ? <KeptImage uri={(small && photo.preview) || photo.url} style={{ width, height }} resizeMode="cover" /> : <View style={{ width, height }} />}
          </TouchableOpacity>
        ))}
      </ScrollView>
      {photos.length > 1 && (
        <View style={[styles.dots, { bottom: dotsAt }]} pointerEvents="none">
          {photos.map((photo, at) => <View key={photo.url} style={[styles.dot, at === shown && styles.dotOn]} />)}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  dots: { position: 'absolute', left: 0, right: 0, flexDirection: 'row', justifyContent: 'center', gap: 8 },
  dot: { width: 7, height: 7, borderRadius: 4, backgroundColor: 'rgba(255,255,255,0.5)' },
  dotOn: { backgroundColor: '#fff' },
});
