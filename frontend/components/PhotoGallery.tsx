import React, { useEffect, useRef, useState } from 'react';
import { Image, Modal, ScrollView, StyleSheet, Text, TouchableOpacity, useWindowDimensions, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';
import { type Photo, PhotoViewer } from './PhotoViewer';

const ACROSS = 3;
const GAP = 3;

interface Props {
  photos: Photo[];
  isOpen: boolean;
  onClose: () => void;
  /** Given for the hiker's own photos, which can be removed. */
  onRemove?: (photo: Photo) => void;
}

const dayOf = (photo: Photo) => {
  if (!photo.date) return 'More photos';
  const date = new Date(photo.date);
  const year = date.getFullYear() === new Date().getFullYear() ? undefined : 'numeric';
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year });
};

/** Every photo, under the day it was taken on. Tap one to see it whole. */
export function PhotoGallery({ photos, isOpen, onClose, onRemove }: Props) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const [viewing, setViewing] = useState<number | null>(null);
  useEffect(() => {
    if (!isOpen) setViewing(null);
  }, [isOpen]);
  // After one is removed, back to the grid. iOS shows a black screen if two full-screen
  // views close at once, so with none left the grid waits for the viewer to go first
  const count = useRef(photos.length);
  useEffect(() => {
    const isRemoved = photos.length < count.current;
    count.current = photos.length;
    if (!isRemoved) return;
    setViewing(null);
    if (photos.length) return;
    const later = setTimeout(onClose, 600);
    return () => clearTimeout(later);
  }, [photos.length]);
  // One full-screen view goes before the other, as when the last photo is removed
  const leaving = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => clearTimeout(leaving.current ?? undefined), []);
  const openReview = (photo: Photo) => {
    setViewing(null);
    leaving.current = setTimeout(() => {
      onClose();
      router.push(`/hike/${photo.hike}`);
    }, 600);
  };
  const size = (width - GAP * (ACROSS - 1)) / ACROSS;

  // The latest day first, and those without a day last
  const sorted = [...photos].sort((a, b) => (b.date ?? '').localeCompare(a.date ?? ''));
  const days: { title: string; from: number; photos: Photo[] }[] = [];
  sorted.forEach((photo, at) => {
    const title = dayOf(photo);
    if (days[days.length - 1]?.title !== title) days.push({ title, from: at, photos: [] });
    days[days.length - 1].photos.push(photo);
  });

  return (
    <Modal visible={isOpen} animationType="slide" onRequestClose={onClose} supportedOrientations={['portrait', 'landscape']}>
      <View style={styles.back}>
        <TouchableOpacity style={[styles.close, { marginTop: insets.top + 8 }]} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close photos">
          <Ionicons name="arrow-back" size={24} color={Colors.text} />
        </TouchableOpacity>
        <ScrollView contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
          {days.map((day) => (
            <View key={day.title}>
              <Text style={styles.day} accessibilityRole="header">{day.title}</Text>
              <View style={styles.grid}>
                {day.photos.map((photo, at) => (
                  <TouchableOpacity key={photo.url} onPress={() => setViewing(day.from + at)} accessibilityRole="imagebutton" accessibilityLabel={`Photo by ${photo.credit}`}>
                    <Image source={{ uri: photo.url }} style={{ width: size, height: size }} resizeMode="cover" />
                  </TouchableOpacity>
                ))}
              </View>
            </View>
          ))}
        </ScrollView>
        <PhotoViewer
          photos={sorted}
          index={viewing}
          onChange={(index) => setViewing((open) => (open === null ? null : index))}
          onClose={() => setViewing(null)}
          onRemove={onRemove}
          onOpenReview={openReview}
        />
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  back: { flex: 1, backgroundColor: Colors.background },
  close: { width: 44, height: 44, borderRadius: 22, marginLeft: Spacing.screen, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center' },
  day: { color: Colors.text, fontSize: 30, fontWeight: '600', paddingHorizontal: Spacing.screen, marginTop: 28, marginBottom: 12 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: GAP },
});
