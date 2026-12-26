import React, { useEffect, useRef, useState } from 'react';
import { Image, ScrollView, StyleSheet, TouchableOpacity, View } from 'react-native';
import type { Photo } from './PhotoViewer';

interface Props {
  photos: Photo[];
  name: string;
  height: number;
  index: number;
  onChange: (index: number) => void;
  onOpen: () => void;
}

/** A trail's photos, trimmed to fill the top of its page. Swipe between them; tap to see one whole. */
export function PhotoHeader({ photos, name, height, index, onChange, onOpen }: Props) {
  const [width, setWidth] = useState(0);
  const pages = useRef<ScrollView>(null);
  // Follows the one left showing in the viewer
  useEffect(() => {
    pages.current?.scrollTo({ x: index * width, animated: false });
  }, [index, width]);

  return (
    <View style={{ height }} onLayout={(event) => setWidth(event.nativeEvent.layout.width)}>
      <ScrollView
        ref={pages}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        scrollEventThrottle={32}
        onScroll={(event) => {
          const next = width ? Math.round(event.nativeEvent.contentOffset.x / width) : index;
          if (next !== index && next >= 0 && next < photos.length) onChange(next);
        }}
      >
        {photos.map((photo) => (
          <TouchableOpacity key={photo.url} activeOpacity={0.9} onPress={onOpen} accessibilityRole="imagebutton" accessibilityLabel={`Photo of ${name}. Show it whole`}>
            <Image source={{ uri: photo.url }} style={{ width, height }} resizeMode="cover" />
          </TouchableOpacity>
        ))}
      </ScrollView>
      {photos.length > 1 && (
        <View style={styles.dots} pointerEvents="none">
          {photos.map((photo, at) => <View key={photo.url} style={[styles.dot, at === index && styles.dotOn]} />)}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  dots: { position: 'absolute', left: 0, right: 0, bottom: 36, flexDirection: 'row', justifyContent: 'center', gap: 8 },
  dot: { width: 7, height: 7, borderRadius: 4, backgroundColor: 'rgba(255,255,255,0.5)' },
  dotOn: { backgroundColor: '#fff' },
});
