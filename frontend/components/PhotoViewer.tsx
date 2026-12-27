import React, { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Animated, Linking, Modal, ScrollView, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { ZoomablePhoto } from './ZoomablePhoto';

export interface Photo {
  url: string;
  /** A small copy, to show in lists and until the whole one arrives. */
  preview?: string;
  /** Where a free photo is from. Hikers' own have neither this nor a licence. */
  source?: string;
  credit: string;
  license?: string;
  /** A hiker's photo, and the day it was taken on. */
  id?: string;
  date?: string | null;
  /** The hike whose review it is on, given for photos shown away from that review. */
  hike?: string;
  /** Longitude and latitude on the trail where it was taken. */
  at?: [number, number] | null;
}

interface Props {
  photos: Photo[];
  /** Which one is showing, or null when closed */
  index: number | null;
  onChange: (index: number) => void;
  onClose: () => void;
  /** Given for the hiker's own photos, which can be removed. */
  onRemove?: (photo: Photo) => void;
  /** Given where the credit can lead to the review the photo is on. */
  onOpenReview?: (photo: Photo) => void;
}

const GAP = 20;

/** A trail's photos, whole, over the page. Swipe or use the arrows. */
export function PhotoViewer({ photos, index, onChange, onClose, onRemove, onOpenReview }: Props) {
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const pages = useRef<ScrollView>(null);
  const isOpen = index !== null;
  const shown = index ?? 0;
  // A strip of black between photos, as they slide past
  const page = width + GAP;
  // A tap on the photo puts the controls away, and another brings them back
  const [isBare, setIsBare] = useState(false);
  // How far the photo has been pulled down, which lets the page show through
  const pull = useRef(new Animated.Value(0)).current;
  const isStill = useRef(false);
  useEffect(() => {
    if (!isOpen) return;
    setIsBare(false);
    pull.setValue(0);
    AccessibilityInfo.isReduceMotionEnabled().then((value) => (isStill.current = value));
  }, [isOpen]);
  // Also after turning the phone, when the pages change width
  useEffect(() => {
    if (isOpen) pages.current?.scrollTo({ x: shown * page, animated: false });
  }, [isOpen, width]);

  const turn = (offset: number) => {
    const next = (shown + offset + photos.length) % photos.length;
    onChange(next);
    // Slides to a neighbour. From one end to the other it goes straight there
    pages.current?.scrollTo({ x: next * page, animated: !isStill.current && Math.abs(next - shown) === 1 });
  };
  const photo = photos[shown];

  return (
    <Modal visible={isOpen} transparent animationType="fade" onRequestClose={onClose} supportedOrientations={['portrait', 'landscape']}>
      <View style={styles.fill} accessibilityViewIsModal onAccessibilityEscape={onClose}>
        <Animated.View style={[styles.back, { opacity: pull.interpolate({ inputRange: [0, 240], outputRange: [1, 0.3], extrapolate: 'clamp' }) }]} />
        <ScrollView
          ref={pages}
          horizontal
          pagingEnabled
          style={{ width: page, flexGrow: 0 }}
          showsHorizontalScrollIndicator={false}
          contentOffset={{ x: shown * page, y: 0 }}
          onMomentumScrollEnd={(event) => onChange(Math.round(event.nativeEvent.contentOffset.x / page))}
        >
          {photos.map((each, at) => (
            <View key={each.url} style={{ width: page, height }}>
              {/* A trail can have many photos: only those within reach are held */}
              {Math.abs(at - shown) <= 2 && (
                <ZoomablePhoto
                  photo={each}
                  width={width}
                  height={height}
                  isShown={at === shown}
                  onTap={() => setIsBare((bare) => !bare)}
                  onPull={(distance) => pull.setValue(distance)}
                  onClose={onClose}
                />
              )}
            </View>
          ))}
        </ScrollView>
        {!isBare && <TouchableOpacity style={[styles.round, styles.close, { top: insets.top + 8 }]} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close photo">
          <Ionicons name="close" size={24} color={Colors.text} />
        </TouchableOpacity>}
        {!isBare && <View style={[styles.foot, { paddingBottom: insets.bottom + 8 }]}>
          {photos.length > 1 && (
            <View style={styles.turns}>
              <TouchableOpacity style={styles.round} onPress={() => turn(-1)} accessibilityRole="button" accessibilityLabel="Previous photo">
                <Ionicons name="chevron-back" size={22} color={Colors.text} />
              </TouchableOpacity>
              <Text style={styles.count}>{shown + 1} / {photos.length}</Text>
              <TouchableOpacity style={styles.round} onPress={() => turn(1)} accessibilityRole="button" accessibilityLabel="Next photo">
                <Ionicons name="chevron-forward" size={22} color={Colors.text} />
              </TouchableOpacity>
            </View>
          )}
          {photo?.source ? (
            <TouchableOpacity style={styles.credit} onPress={() => Linking.openURL(photo.source!)} accessibilityRole="link">
              <Text style={styles.creditText}>Photo: {photo.credit}, {photo.license}, via Wikimedia Commons</Text>
            </TouchableOpacity>
          ) : photo?.hike && onOpenReview ? (
            <TouchableOpacity style={[styles.credit, styles.toReview]} onPress={() => onOpenReview(photo)} accessibilityRole="link" accessibilityLabel={`Photo: ${photo.credit}. Open their review`}>
              <Text style={styles.creditLink}>Photo: {photo.credit}</Text>
              <Ionicons name="chevron-forward" size={14} color={Colors.primary} />
            </TouchableOpacity>
          ) : (
            photo && (
              <View style={styles.credit}>
                <Text style={styles.creditText}>Photo: {photo.credit}</Text>
                {onRemove && (
                  <TouchableOpacity style={styles.remove} onPress={() => onRemove(photo)} accessibilityRole="button">
                    <Ionicons name="trash-outline" size={18} color={Colors.error} />
                    <Text style={styles.removeText}>Remove this photo</Text>
                  </TouchableOpacity>
                )}
              </View>
            )
          )}
        </View>}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  back: { ...StyleSheet.absoluteFillObject, backgroundColor: '#000' },
  round: { width: 44, height: 44, borderRadius: 22, backgroundColor: 'rgba(0,0,0,0.5)', alignItems: 'center', justifyContent: 'center' },
  close: { position: 'absolute', right: 16 },
  foot: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 16, gap: 8 },
  turns: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 16 },
  count: { color: Colors.text, fontSize: 15, fontWeight: '600', minWidth: 48, textAlign: 'center', fontVariant: ['tabular-nums'], textShadowColor: '#000', textShadowRadius: 4 },
  remove: { flexDirection: 'row', alignSelf: 'center', minHeight: 44, paddingHorizontal: 20, gap: 6, alignItems: 'center', borderRadius: 22, backgroundColor: 'rgba(255,255,255,0.12)' },
  removeText: { color: Colors.error, fontSize: 14, fontWeight: '600' },
  credit: { minHeight: 44, justifyContent: 'center', alignItems: 'center', gap: 12 },
  toReview: { flexDirection: 'row', alignSelf: 'center', paddingHorizontal: 20, gap: 4 },
  creditLink: { color: Colors.primary, fontSize: 15, fontWeight: '600', textShadowColor: '#000', textShadowRadius: 4 },
  // Readable over a zoomed photo, which runs under it
  creditText: { color: Colors.text, fontSize: 13, textAlign: 'center', textShadowColor: '#000', textShadowRadius: 4 },
});
