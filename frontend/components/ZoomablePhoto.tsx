import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, Platform, Pressable, ScrollView, StyleSheet } from 'react-native';
import { Colors } from '../constants/Colors';
import { KeptImage } from './KeptImage';
import type { Photo } from './PhotoViewer';

const DOUBLE_TAP_MS = 260;
const CLOSING_PULL = 90;
const ZOOM = 2.5;

interface Props {
  photo: Photo;
  width: number;
  height: number;
  isShown: boolean;
  onTap: () => void;
  onPull: (distance: number) => void;
  onClose: () => void;
}

/**
 * One photo, handled as in Apple's Photos: pinch or double tap to zoom, and pull down to close.
 * The scroll view does the moving, so it has the weight and bounce of the rest of iOS.
 */
export function ZoomablePhoto({ photo, width, height, isShown, onTap, onPull, onClose }: Props) {
  const scroller = useRef<ScrollView>(null);
  const zoom = useRef(1);
  const waiting = useRef<ReturnType<typeof setTimeout> | null>(null);

  const zoomTo = (x: number, y: number, scale: number, animated = true) => {
    if (Platform.OS !== 'ios') return;
    const size = { width: width / scale, height: height / scale };
    scroller.current?.getScrollResponder()?.scrollResponderZoomTo({ x: x - size.width / 2, y: y - size.height / 2, ...size, animated });
    zoom.current = scale;
  };

  // Swiped away from, it goes back to its whole self
  useEffect(() => {
    if (!isShown && zoom.current > 1) zoomTo(width / 2, height / 2, 1, false);
  }, [isShown]);
  useEffect(() => () => clearTimeout(waiting.current ?? undefined), []);

  // The black bars around the photo grow with it, and aren't somewhere to scroll to
  const [shape, setShape] = useState(width / height);
  const [scale, setScale] = useState(1);
  const bar = { x: (width - Math.min(width, height * shape)) / 2, y: (height - Math.min(height, width / shape)) / 2 };
  const trim = (side: number, length: number) => -Math.max(0, Math.min(side * scale, (length * (scale - 1)) / 2));
  const sides = trim(bar.x, width);
  const ends = trim(bar.y, height);

  const tap = (x: number, y: number) => {
    if (waiting.current) {
      clearTimeout(waiting.current);
      waiting.current = null;
      zoomTo(x, y, zoom.current > 1.01 ? 1 : ZOOM);
      return;
    }
    waiting.current = setTimeout(() => {
      waiting.current = null;
      onTap();
    }, DOUBLE_TAP_MS);
  };

  return (
    <ScrollView
      ref={scroller}
      style={{ width, height }}
      maximumZoomScale={4}
      minimumZoomScale={1}
      contentInset={{ top: ends, bottom: ends, left: sides, right: sides }}
      automaticallyAdjustContentInsets={false}
      alwaysBounceVertical
      showsHorizontalScrollIndicator={false}
      showsVerticalScrollIndicator={false}
      scrollEventThrottle={16}
      onScroll={(event) => {
        const { contentOffset, zoomScale = 1 } = event.nativeEvent;
        zoom.current = zoomScale;
        setScale(Math.round(Math.max(zoomScale, 1) * 50) / 50);
        if (isShown) onPull(zoomScale <= 1.01 ? Math.max(-contentOffset.y, 0) : 0);
      }}
      onScrollEndDrag={(event) => {
        const { contentOffset, zoomScale = 1 } = event.nativeEvent;
        if (zoomScale <= 1.01 && contentOffset.y < -CLOSING_PULL) onClose();
      }}
    >
      <Pressable onPress={(event) => tap(event.nativeEvent.locationX, event.nativeEvent.locationY)} style={{ width, height }}>
        {/* Seen only until the photo arrives over it */}
        <ActivityIndicator style={StyleSheet.absoluteFill} color={Colors.textSecondary} />
        {/* The small copy, sharp enough to look at while the whole one comes */}
        {photo.preview && <KeptImage uri={photo.preview} style={StyleSheet.absoluteFill} resizeMode="contain" />}
        <Image source={{ uri: photo.url }} style={{ width, height }} resizeMode="contain" onLoad={({ nativeEvent: { source } }) => source?.height && setShape(source.width / source.height)} accessibilityLabel={`Photo by ${photo.credit}`} />
      </Pressable>
    </ScrollView>
  );
}
