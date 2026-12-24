import { useState } from 'react';
import { Platform } from 'react-native';
import * as DocumentPicker from 'expo-document-picker';
import { useAuth } from '../context/AuthContext';
import { notify } from '../lib/dialogs';
import type { Suggestion } from '../lib/sections';

// Phones have no reliable file type for GPX, so there every file can be picked and the server checks it.
const FILE_TYPES = Platform.OS === 'web' ? '.gpx,application/gpx+xml' : '*/*';

export interface GpxUpload {
  activity: any;
  /** The trail the track follows, or null if it's in the staging area. */
  route_id: number | null;
  already_logged: boolean;
  /** Set when the track covers only part of a trail. */
  suggestion?: Suggestion | null;
}

/** Lets the user pick a GPX file and uploads it. Resolves to null if they cancel or it fails. */
export function useGpxUpload() {
  const { api } = useAuth();
  const [isUploading, setIsUploading] = useState(false);

  const pickAndUpload = async (): Promise<GpxUpload | null> => {
    try {
      const picked = await DocumentPicker.getDocumentAsync({ type: FILE_TYPES, copyToCacheDirectory: true, base64: false });
      if (picked.canceled) return null;
      const { uri, name, file } = picked.assets[0];

      setIsUploading(true);
      const body = new FormData();
      // React Native uploads a file from its uri; browsers need the File itself.
      body.append('file', file ?? ({ uri, name, type: 'application/gpx+xml' } as any));
      return await api<GpxUpload>('/activities/gpx', { method: 'POST', body });
    } catch (e: any) {
      notify("Couldn't add that hike", e.message);
      return null;
    } finally {
      setIsUploading(false);
    }
  };

  return { pickAndUpload, isUploading };
}
