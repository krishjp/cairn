import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import * as DocumentPicker from 'expo-document-picker';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { writeSaved } from '../lib/offline/saved';
import type { LinePoint } from '../lib/trailMap';

interface Plan {
  name: string;
  length_m: number;
  line: LinePoint[];
  gpx: string;
}

/** Brings in a route planned elsewhere, to keep on this phone and follow. */
export function ImportRoute() {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [error, setError] = useState<string | null>(null);

  const pick = () =>
    run(async () => {
      setError(null);
      try {
        const picked = await DocumentPicker.getDocumentAsync({ type: '*/*', copyToCacheDirectory: true, base64: false });
        if (picked.canceled) return;
        const { uri, name } = picked.assets[0];
        const body = new FormData();
        body.append('file', { uri, name, type: 'application/gpx+xml' } as any);
        const plan = await api<Plan>('/routes/plan', { method: 'POST', body });
        const id = -Date.now();
        writeSaved({
          id,
          savedAt: new Date().toISOString(),
          trail: { id, name: plan.name, length_m: plan.length_m, planned: true },
          line: plan.line,
          points: [],
          gpx: plan.gpx,
          tiles: '',
          parts: [],
        });
        router.push(`/route/${id}`);
      } catch (e: any) {
        setError(e.message);
      }
    });

  return (
    <View style={styles.box}>
      <TouchableOpacity style={styles.button} onPress={pick} disabled={isBusy} accessibilityRole="button">
        <Ionicons name="cloud-upload-outline" size={20} color={Colors.primary} />
        <Text style={styles.label}>{isBusy ? 'Reading...' : 'Import a GPX route'}</Text>
      </TouchableOpacity>
      {error && <Text style={styles.error} accessibilityRole="alert">{error}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { marginBottom: 16 },
  button: { flexDirection: 'row', minHeight: 48, gap: 8, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: Colors.primary, borderRadius: Radius.control },
  label: { color: Colors.primary, fontSize: 16, fontWeight: '600' },
  error: { color: Colors.text, fontSize: 14, textAlign: 'center', marginTop: 8 },
});
