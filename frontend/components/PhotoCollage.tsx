import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { KeptImage } from './KeptImage';
import type { Photo } from './PhotoViewer';

interface Props {
  /** Two or more. */
  photos: Photo[];
  name: string;
  height: number;
  onOpen: (index: number) => void;
  /** How far up the count of further photos sits, where the page is drawn over the collage's foot. */
  countAt?: number;
}

const SHOWN = 3;

/**
 * Several photos at once, where a window has room for them: the first large, up to two more
 * beside it, and how many others there are. Each opens the same full view as a single photo.
 */
export function PhotoCollage({ photos, name, height, onOpen, countAt = 8 }: Props) {
  const shown = photos.slice(0, SHOWN);
  const further = photos.length - shown.length;

  const tile = (photo: Photo, at: number) => {
    const isLast = at === shown.length - 1 && further > 0;
    // The large tiles need the whole picture to stay sharp; the small ones don't
    const uri = (shown.length === SHOWN && at > 0 && photo.preview) || photo.url;
    return (
      <TouchableOpacity
        key={photo.url}
        style={styles.tile}
        activeOpacity={0.9}
        onPress={() => onOpen(at)}
        accessibilityRole="imagebutton"
        accessibilityLabel={`Photo ${at + 1} of ${photos.length} of ${name}. Show it whole`}
      >
        <KeptImage uri={uri} style={styles.image} resizeMode="cover" />
        {isLast && (
          <View style={[styles.count, { bottom: countAt }]} pointerEvents="none">
            <Text style={styles.countText}>+{further}</Text>
          </View>
        )}
      </TouchableOpacity>
    );
  };

  return (
    <View style={[styles.row, { height }]}>
      <View style={shown.length === SHOWN ? styles.lead : styles.half}>{tile(shown[0], 0)}</View>
      <View style={styles.half}>{shown.slice(1).map((photo, at) => tile(photo, at + 1))}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: 3 },
  lead: { flex: 2 },
  half: { flex: 1, gap: 3 },
  tile: { flex: 1, overflow: 'hidden' },
  // Out of the layout, so a picture's own size never stretches its tile
  image: { position: 'absolute', width: '100%', height: '100%' },
  count: { position: 'absolute', right: 8, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, backgroundColor: 'rgba(0,0,0,0.65)' },
  countText: { color: '#fff', fontSize: 15, fontWeight: '700' },
});
