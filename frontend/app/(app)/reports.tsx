import { Redirect, router } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { Image, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { LoadError } from '../../components/LoadError';
import { LoadingBar } from '../../components/LoadingBar';
import { PageScroll } from '../../components/PageScroll';
import { PeopleHeader } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { usePageTitle } from '../../hooks/usePageTitle';
import { confirm, notify } from '../../lib/dialogs';
import { mediaUrl } from '../../lib/media';

interface Report {
  id: string;
  reason: string;
  reported_at: string;
  user: string;
  username: string;
  avatar: string | null;
  activity_id: string | null;
  trail: string | null;
  text: string | null;
  photos: { url: string }[];
}

/** What hikers have reported, oldest first, for an admin to answer. */
export default function ReportsScreen() {
  const { user, api } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('Reports');
  const [found, setFound] = useState<{ total: number; reports: Report[] } | null>(null);
  const [hasError, setHasError] = useState(false);
  const { isBusy, run } = useOneAtATime();

  const load = useCallback(
    () =>
      api<{ total: number; reports: Report[] }>('/admin/reports')
        .then((result) => {
          setFound(result);
          setHasError(false);
        })
        .catch(() => setHasError(true)),
    [api]
  );
  useEffect(() => {
    if (user?.isAdmin) load();
  }, [load, user?.isAdmin]);

  if (!user?.isAdmin) return <Redirect href="/dashboard" />;

  const answer = (report: Report, action: 'dismiss' | 'remove' | 'delete-account', question?: [string, string, string]) =>
    !isBusy &&
    run(async () => {
      if (question && !(await confirm(...question))) return;
      try {
        await api(`/admin/reports/${report.id}/${action}`, { method: 'POST' });
      } catch (e: any) {
        notify('That didn’t work', e.message);
      }
      await load();
    });

  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
        <PeopleHeader word="reports" definition={found ? `${found.total} waiting.` : 'What hikers have reported.'} />
        <View style={styles.body}>
          {hasError && !found ? (
            <LoadError message="Couldn’t load the reports." onRetry={load} />
          ) : !found ? (
            <LoadingBar />
          ) : (
            found.reports.map((report) => (
              <View key={report.id} style={styles.card}>
                <Text style={styles.title}>{report.user} (@{report.username})</Text>
                <Text style={styles.note}>
                  {report.activity_id ? `Hike on ${report.trail ?? 'a trail'}` : 'Profile'} • {report.reason} • {new Date(report.reported_at).toLocaleString()}
                </Text>
                {report.text && <Text style={styles.text}>"{report.text}"</Text>}
                <View style={styles.photos}>
                  {report.photos.map((photo) => (
                    <Image key={photo.url} source={{ uri: mediaUrl(photo.url) }} style={styles.photo} accessibilityLabel="Reported photo" />
                  ))}
                  {!report.activity_id && report.avatar && <Image source={{ uri: mediaUrl(report.avatar) }} style={styles.photo} accessibilityLabel="Reported profile photo" />}
                </View>
                {report.activity_id && (
                  <Action label="Open the hike" onPress={() => router.push(`/hike/${report.activity_id}`)} />
                )}
                <Action label="Keep it" onPress={() => answer(report, 'dismiss')} />
                <Action
                  label={report.activity_id ? 'Remove review text and photos' : 'Remove profile photo'}
                  onPress={() => answer(report, 'remove', ['Remove this?', 'It can’t be brought back.', 'Remove'])}
                />
                <Action
                  label="Delete their account"
                  isDestructive
                  onPress={() => answer(report, 'delete-account', [`Delete ${report.user}’s account?`, 'Everything in it is removed for good.', 'Delete account'])}
                />
              </View>
            ))
          )}
        </View>
      </PageScroll>
    </Screen>
  );
}

function Action({ label, onPress, isDestructive }: { label: string; onPress: () => void; isDestructive?: boolean }) {
  return (
    <TouchableOpacity style={styles.action} onPress={onPress} accessibilityRole="button">
      <Text style={[styles.actionText, isDestructive && { color: Colors.error }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: Spacing.screen, gap: 16 },
  card: { padding: Spacing.card, borderRadius: Radius.control, borderWidth: 1, borderColor: Colors.border, gap: 6 },
  title: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  note: { color: Colors.textSecondary, fontSize: 13 },
  text: { color: Colors.text, fontSize: 16, fontStyle: 'italic' },
  photos: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  photo: { width: 88, height: 88, borderRadius: 6 },
  action: { minHeight: 44, justifyContent: 'center' },
  actionText: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
});
