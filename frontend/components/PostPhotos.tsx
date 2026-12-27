import React, { useEffect, useRef, useState } from 'react';
import { Image, StyleSheet, useWindowDimensions, View } from 'react-native';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { mediaUrl } from '../lib/media';
import { useIsWide, useWideHeight } from '../hooks/useWide';
import { PhotoCollage } from './PhotoCollage';
import { PhotoHeader } from './PhotoHeader';
import { type Photo, PhotoViewer } from './PhotoViewer';

/**
 * The photos on a review, in a list of them: small previews to swipe between, tap to see one
 * whole. The whole one is fetched while its preview is on screen, so that it is there when asked for.
 */
export function PostPhotos({ photos, name, height = 220 }: { photos: Photo[]; name: string; height?: number }) {
  const [index, setIndex] = useState(0);
  const [viewing, setViewing] = useState<number | null>(null);
  const shown = photos.map((photo) => ({ ...photo, url: mediaUrl(photo.url), preview: photo.preview && mediaUrl(photo.preview) }));
  // A reload can bring fewer
  const at = Math.min(index, shown.length - 1);

  const box = useRef<View>(null);
  const window = useWindowDimensions();
  const [boxWidth, setBoxWidth] = useState(0);
  const tall = useWideHeight(height, boxWidth);
  // The small copies would look soft across a desktop window
  const isWide = useIsWide();
  const [isNear, setIsNear] = useState(false);
  // Looked at now and then, as a scroll view doesn't say what is on screen
  useEffect(() => {
    if (isNear) return;
    const look = setInterval(() => {
      box.current?.measureInWindow((_x, y, _width, tall) => {
        if (tall > 0 && y < window.height && y + tall > 0) setIsNear(true);
      });
    }, 500);
    return () => clearInterval(look);
  }, [isNear, window.height]);
  const whole = shown[at]?.url;
  useEffect(() => {
    // Only saves a wait later, so a failure here says nothing
    if (isNear && whole) Image.prefetch(whole)?.catch(() => {});
  }, [isNear, whole]);

  // The viewer goes before the page changes: iOS can show a black screen otherwise
  const leaving = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => clearTimeout(leaving.current ?? undefined), []);
  const openReview = (photo: Photo) => {
    setViewing(null);
    leaving.current = setTimeout(() => router.push(`/hike/${photo.hike}`), 600);
  };

  return (
    <View ref={box} collapsable={false} style={styles.photos} onLayout={(event) => setBoxWidth(event.nativeEvent.layout.width)}>
      {isWide && shown.length > 1 ? (
        <PhotoCollage
          photos={shown}
          name={name}
          height={tall}
          onOpen={(chosen) => {
            setIndex(chosen);
            setViewing(chosen);
          }}
        />
      ) : (
        <PhotoHeader photos={shown} name={name} height={tall} dotsAt={10} small={!isWide} index={at} onChange={setIndex} onOpen={() => setViewing(at)} />
      )}
      <PhotoViewer
        photos={shown}
        index={viewing}
        onChange={(next) => {
          setViewing((open) => (open === null ? null : next));
          setIndex(next);
        }}
        onClose={() => setViewing(null)}
        onOpenReview={openReview}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  photos: { marginBottom: 16, borderRadius: Radius.control, overflow: 'hidden', backgroundColor: Colors.surfaceSecondary },
});
