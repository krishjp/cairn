import React, { useState } from 'react';
import { Image, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useRemovePhoto } from '../hooks/useRemovePhoto';
import { useIsWide, useWideHeight } from '../hooks/useWide';
import { mediaUrl } from '../lib/media';
import { removeUpload, retryUpload, useUploads } from '../lib/photoQueue';
import { PhotoGallery } from './PhotoGallery';
import { PhotoCollage } from './PhotoCollage';
import { PhotoHeader } from './PhotoHeader';
import type { Photo } from './PhotoViewer';

interface Props {
  activityId: string;
  name: string;
  photos: Photo[];
  /** The hiker's own reviewed hike, whose photos they can remove. */
  canAdd: boolean;
  onChanged: () => void;
}

/** The photos on one review, shown like a trail's, and those still on their way. */
export function ReviewPhotos({ activityId, name, photos, canAdd, onChanged }: Props) {
  const { user } = useAuth();
  const waiting = useUploads(user?.id).filter((each) => each.activityId === activityId);
  const [index, setIndex] = useState(0);
  const [isOpen, setIsOpen] = useState(false);
  const [boxWidth, setBoxWidth] = useState(0);
  const height = useWideHeight(260, boxWidth);
  const isWide = useIsWide();
  const shown = photos.map((photo) => ({ ...photo, url: mediaUrl(photo.url) }));

  const removePhoto = useRemovePhoto(onChanged);

  if (!shown.length && !waiting.length) return null;

  return (
    <View style={styles.section} onLayout={(event) => setBoxWidth(event.nativeEvent.layout.width)}>
      {shown.length > 0 && (
        <View style={styles.header}>
          {isWide && shown.length > 1 ? (
            <PhotoCollage photos={shown} name={name} height={height} onOpen={() => setIsOpen(true)} />
          ) : (
            <PhotoHeader photos={shown} name={name} height={height} index={index % shown.length} onChange={setIndex} onOpen={() => setIsOpen(true)} />
          )}
        </View>
      )}
      {waiting.map((each) => (
        <View key={each.id} style={styles.waiting}>
          <Image source={{ uri: each.uri }} style={styles.thumbnail} />
          <Text style={styles.status} accessibilityLiveRegion="polite">{each.error ?? 'Uploading. You can leave this page.'}</Text>
          {each.error && (
            <TouchableOpacity style={styles.action} onPress={() => retryUpload(each.id)} accessibilityRole="button" accessibilityLabel="Try this photo again">
              <Ionicons name="refresh" size={20} color={Colors.primary} />
            </TouchableOpacity>
          )}
          <TouchableOpacity style={styles.action} onPress={() => removeUpload(each.id)} accessibilityRole="button" accessibilityLabel="Don't upload this photo">
            <Ionicons name="close" size={20} color={Colors.textSecondary} />
          </TouchableOpacity>
        </View>
      ))}
      <PhotoGallery photos={shown} isOpen={isOpen} onClose={() => setIsOpen(false)} onRemove={canAdd ? removePhoto : undefined} />
    </View>
  );
}

const styles = StyleSheet.create({
  section: { marginTop: 24, gap: 8 },
  header: { borderRadius: Radius.control, overflow: 'hidden' },
  waiting: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  thumbnail: { width: 48, height: 48, borderRadius: 8 },
  status: { flex: 1, color: Colors.textSecondary, fontSize: 13 },
  action: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
