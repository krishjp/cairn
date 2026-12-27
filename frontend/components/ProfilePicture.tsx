import React from 'react';
import { Platform, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useMyPicture } from '../hooks/useMyPicture';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { confirm, notify } from '../lib/dialogs';
import { pickPhotos } from '../lib/media';
import { addUploads, removeUpload } from '../lib/photoQueue';
import { Avatar } from './Avatar';
import { LoadingBar } from './LoadingBar';

/** The hiker's picture, to add, change or remove. */
export function ProfilePicture() {
  const { api, user } = useAuth();
  const { picture, waiting, reload } = useMyPicture();

  const picking = useOneAtATime();

  const pick = async () => {
    try {
      const [photo] = await pickPhotos(1, true);
      if (photo && user) addUploads(user.id, [photo]);
    } catch {
      notify("Couldn't use that photo", 'Please try another.');
    }
  };

  // The photo library with its crop step is slow to open. Not on the web, where
  // closing the file chooser may never be heard of, which would leave this stuck
  const change = () => (Platform.OS === 'web' ? pick() : picking.run(pick));

  const remove = async () => {
    if (!(await confirm('Remove your picture?', 'Your initial shows instead.', 'Remove'))) return;
    if (waiting) removeUpload(waiting.id);
    try {
      await api('/me/avatar', { method: 'DELETE' });
      reload();
    } catch (e: any) {
      notify("Couldn't remove it", e.message);
    }
  };

  return (
    <View style={styles.box}>
      <Avatar name={user?.name ?? 'U'} picture={picture} style={styles.circle} textStyle={styles.letter} />
      <View style={styles.actions}>
        <TouchableOpacity
          style={styles.action}
          onPress={change}
          disabled={picking.isBusy}
          accessibilityRole="button"
          accessibilityState={{ disabled: picking.isBusy, busy: picking.isBusy }}
        >
          <Text style={[styles.change, picking.isBusy && styles.opening]}>{picture ? 'Change picture' : 'Add a picture'}</Text>
        </TouchableOpacity>
        {picture && (
          <TouchableOpacity style={styles.action} onPress={remove} accessibilityRole="button">
            <Text style={styles.remove}>Remove</Text>
          </TouchableOpacity>
        )}
      </View>
      {picking.isBusy && <LoadingBar />}
      {waiting && <Text style={styles.remove}>{waiting.error ?? 'Uploading...'}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: 'center', gap: 4, marginBottom: 16 },
  circle: { width: 96, height: 96, borderRadius: Radius.card, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center' },
  letter: { color: Colors.text, fontSize: 36, fontWeight: '300' },
  actions: { flexDirection: 'row', gap: 24 },
  action: { minHeight: 44, justifyContent: 'center' },
  change: { color: Colors.primary, fontSize: 15, fontWeight: '600' },
  remove: { color: Colors.textSecondary, fontSize: 14 },
  opening: { opacity: 0.5 },
});
