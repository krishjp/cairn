import React, { useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { Colors } from '../constants/Colors';
import { useGpxUpload } from '../hooks/useGpxUpload';
import { notify } from '../lib/dialogs';
import { MatchSheet } from './MatchSheet';

const openRankings = () => router.dismissTo('/dashboard?view=mylist');

/** Adds a hike from a GPX file, then goes on to rank it, or to find its trail. */
export function UploadGpx() {
  const { pickAndUpload, isUploading } = useGpxUpload();
  const [unmatched, setUnmatched] = useState<any>(null);

  const add = async () => {
    const upload = await pickAndUpload();
    if (!upload) return;
    if (upload.already_logged) {
      openRankings();
      notify('Already added', 'This hike is already in your list.');
    } else if (upload.route_id) {
      router.push(`/ranking?fixed_id=${upload.route_id}&activity_id=${upload.activity.id}&logged=1`);
    } else {
      // It waits under "unranked", and its trail can be found right away
      setUnmatched({ ...upload.activity, suggestion: upload.suggestion });
    }
  };

  return (
    <>
      <TouchableOpacity style={styles.button} onPress={add} disabled={isUploading} accessibilityRole="button" accessibilityLabel={isUploading ? 'Adding your hike' : 'Upload a GPX file'}>
        {isUploading ? <ActivityIndicator size="small" color={Colors.primary} /> : <Ionicons name="cloud-upload-outline" size={18} color={Colors.primary} />}
        <Text style={styles.text}>{isUploading ? 'Adding your hike...' : 'Upload a GPX file'}</Text>
      </TouchableOpacity>
      <MatchSheet
        activity={unmatched}
        onClose={() => {
          setUnmatched(null);
          openRankings();
        }}
      />
    </>
  );
}

const styles = StyleSheet.create({
  button: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, alignSelf: 'flex-start' },
  text: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
});
