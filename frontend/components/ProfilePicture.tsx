import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { useMyPicture } from '../hooks/useMyPicture';
import { confirm, notify } from '../lib/dialogs';
import { pickPhotos } from '../lib/media';
import { addUploads, removeUpload } from '../lib/photoQueue';
import { Avatar } from './Avatar';

/** The hiker's picture, to add, change or remove. */
export function ProfilePicture() {
  const { api, user } = useAuth();
  const { picture, waiting, reload } = useMyPicture();

  const change = async () => {
    try {
      const [photo] = await pickPhotos(1, true);
      if (photo && user) addUploads(user.id, [photo]);
    } catch {
      notify("Couldn't use that photo", 'Please try another.');
    }
  };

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
      <TouchableOpacity onPress={change} accessibilityRole="button" accessibilityLabel="Change profile picture">
        <Avatar name={user?.name ?? 'U'} picture={picture} style={styles.circle} textStyle={styles.letter} />
      </TouchableOpacity>
      <View style={styles.actions}>
        <TouchableOpacity style={styles.action} onPress={change} accessibilityRole="button">
          <Text style={styles.change}>{picture ? 'Change picture' : 'Add a picture'}</Text>
        </TouchableOpacity>
        {picture && (
          <TouchableOpacity style={styles.action} onPress={remove} accessibilityRole="button">
            <Text style={styles.remove}>Remove</Text>
          </TouchableOpacity>
        )}
      </View>
      {waiting && <Text style={styles.remove}>{waiting.error ?? 'Uploading...'}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: 'center', gap: 4, marginBottom: 16 },
  circle: { width: 96, height: 96, borderRadius: 48, backgroundColor: Colors.surfaceSecondary, alignItems: 'center', justifyContent: 'center' },
  letter: { color: Colors.text, fontSize: 36, fontWeight: '300' },
  actions: { flexDirection: 'row', gap: 24 },
  action: { minHeight: 44, justifyContent: 'center' },
  change: { color: Colors.primary, fontSize: 15, fontWeight: '600' },
  remove: { color: Colors.textSecondary, fontSize: 14 },
});
