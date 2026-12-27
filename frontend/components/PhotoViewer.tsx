import React, { useEffect, useRef } from 'react';
import { Image, Linking, Modal, ScrollView, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';

export interface Photo {
  url: string;
  /** Where a free photo is from. Hikers' own have neither this nor a licence. */
  source?: string;
  credit: string;
  license?: string;
  /** A hiker's photo, and the day it was taken on. */
  id?: string;
  date?: string | null;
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
}

/** A trail's photos, whole, over the page. Swipe or use the arrows. */
export function PhotoViewer({ photos, index, onChange, onClose, onRemove }: Props) {
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const pages = useRef<ScrollView>(null);
  const isOpen = index !== null;
  const shown = index ?? 0;
  // Also after turning the phone, when the pages change width
  useEffect(() => {
    if (isOpen) pages.current?.scrollTo({ x: shown * width, animated: false });
  }, [isOpen, width]);

  const turn = (offset: number) => {
    const next = (shown + offset + photos.length) % photos.length;
    onChange(next);
    pages.current?.scrollTo({ x: next * width, animated: false });
  };
  const photo = photos[shown];

  return (
    <Modal visible={isOpen} animationType="fade" onRequestClose={onClose} supportedOrientations={['portrait', 'landscape']}>
      <View style={styles.back}>
        <ScrollView
          ref={pages}
          horizontal
          pagingEnabled
          showsHorizontalScrollIndicator={false}
          contentOffset={{ x: shown * width, y: 0 }}
          onMomentumScrollEnd={(event) => onChange(Math.round(event.nativeEvent.contentOffset.x / width))}
        >
          {photos.map((each) => (
            <Image key={each.url} source={{ uri: each.url }} style={{ width, height }} resizeMode="contain" accessibilityLabel={`Photo by ${each.credit}`} />
          ))}
        </ScrollView>
        <TouchableOpacity style={[styles.round, styles.close, { top: insets.top + 8 }]} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close photo">
          <Ionicons name="close" size={24} color={Colors.text} />
        </TouchableOpacity>
        <View style={[styles.foot, { paddingBottom: insets.bottom + 8 }]}>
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
          ) : (
            photo && (
              <View style={styles.credit}>
                <Text style={styles.creditText}>Photo: {photo.credit}</Text>
                {onRemove && (
                  <TouchableOpacity style={styles.credit} onPress={() => onRemove(photo)} accessibilityRole="button">
                    <Text style={styles.creditText}>Remove this photo</Text>
                  </TouchableOpacity>
                )}
              </View>
            )
          )}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  back: { flex: 1, backgroundColor: '#000' },
  round: { width: 44, height: 44, borderRadius: 22, backgroundColor: 'rgba(0,0,0,0.5)', alignItems: 'center', justifyContent: 'center' },
  close: { position: 'absolute', right: 16 },
  foot: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 16 },
  turns: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 16 },
  count: { color: Colors.text, fontSize: 13, fontWeight: '600' },
  credit: { minHeight: 44, justifyContent: 'center' },
  creditText: { color: Colors.textSecondary, fontSize: 11, textAlign: 'center' },
});
