import React, { useState } from 'react';
import { Image, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { notify } from '../lib/dialogs';
import { useRemovePhoto } from '../hooks/useRemovePhoto';
import { mediaUrl, pickPhotos } from '../lib/media';
import { addUploads, removeUpload, retryUpload, useUploads } from '../lib/photoQueue';
import { PhotoGallery } from './PhotoGallery';
import { PhotoHeader } from './PhotoHeader';
import type { Photo } from './PhotoViewer';

/** The server's limit for one review. */
const MAX_PHOTOS = 10;

interface Props {
  activityId: string;
  name: string;
  photos: Photo[];
  /** The hiker's own reviewed hike takes photos. */
  canAdd: boolean;
  onChanged: () => void;
}

/** The photos on one review, shown like a trail's, and those still on their way. */
export function ReviewPhotos({ activityId, name, photos, canAdd, onChanged }: Props) {
  const { user } = useAuth();
  const waiting = useUploads(user?.id).filter((each) => each.activityId === activityId);
  const [index, setIndex] = useState(0);
  const [isOpen, setIsOpen] = useState(false);
  const shown = photos.map((photo) => ({ ...photo, url: mediaUrl(photo.url) }));
  const room = MAX_PHOTOS - photos.length - waiting.length;

  const add = async () => {
    try {
      const picked = await pickPhotos(room);
      if (picked.length && user) addUploads(user.id, picked, activityId);
    } catch {
      notify("Couldn't add those photos", 'Please try again.');
    }
  };

  const removePhoto = useRemovePhoto(onChanged);

  if (!shown.length && !waiting.length && !canAdd) return null;

  return (
    <View style={styles.section}>
      {shown.length > 0 && (
        <View style={styles.header}>
          <PhotoHeader photos={shown} name={name} height={260} index={index % shown.length} onChange={setIndex} onOpen={() => setIsOpen(true)} />
        </View>
      )}
      {canAdd && shown.length > 0 && (
        <TouchableOpacity style={styles.remove} onPress={() => removePhoto(shown[index % shown.length])} accessibilityRole="button">
          <Ionicons name="trash-outline" size={18} color={Colors.error} />
          <Text style={styles.removeText}>Remove this photo</Text>
        </TouchableOpacity>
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
      {canAdd && room > 0 && (
        <TouchableOpacity style={styles.add} onPress={add} accessibilityRole="button">
          <Ionicons name="camera-outline" size={20} color={Colors.primary} />
          <Text style={styles.addText}>Add photos</Text>
        </TouchableOpacity>
      )}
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
  remove: { flexDirection: 'row', minHeight: 44, gap: 6, alignItems: 'center', justifyContent: 'center' },
  removeText: { color: Colors.error, fontSize: 14, fontWeight: '600' },
  add: { flexDirection: 'row', minHeight: 48, gap: 8, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.primary, borderRadius: Radius.control },
  addText: { color: Colors.primary, fontSize: 16, fontWeight: '600' },
});
