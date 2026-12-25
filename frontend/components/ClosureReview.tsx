import React, { useState } from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Colors } from '../constants/Colors';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { formatMiles } from '../lib/format';
import { ClosureSuggestion, noticeSource, toDraft } from '../lib/notices';
import { NoticeForm } from './NoticeForm';
import { reviewCard } from './reviewCard';
import { SheetButton, sheetStyles } from './Sheet';
import { TrailNotices } from './TrailNotices';

/** Asks an admin what to tell hikers about a closure that a park has published, or no longer has. */
export function ClosureReview({ closure, onDone }: { closure: ClosureSuggestion; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [error, setError] = useState<string | null>(null);
  const { trail, notice, other_notices: others, version } = closure;

  const post = async (action: 'publish' | 'end' | 'dismiss', body: object = {}) => {
    await api(`/admin/closures/${closure.id}/${action}`, { method: 'POST', body: { ...body, version } });
    await onDone();
  };
  const send = (action: 'end' | 'dismiss') =>
    run(async () => {
      setError(null);
      await post(action).catch((e: any) => setError(e.message));
    });
  const alert = error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>;
  const link = (
    <TouchableOpacity style={styles.link} onPress={() => Linking.openURL(closure.source_url)} accessibilityRole="link">
      <Text style={styles.linkText}>{noticeSource({ source_url: closure.source_url, checked_on: closure.seen_on })}</Text>
    </TouchableOpacity>
  );

  if (closure.is_gone) {
    return (
      <View style={reviewCard.card}>
        <Text style={reviewCard.name} accessibilityRole="header">{trail.name}</Text>
        <Text style={reviewCard.about}>{closure.source} no longer lists this closure. Look at the park&apos;s page, then end its notice or keep it.</Text>
        {notice && <TrailNotices isOpen notices={[notice]} />}
        {alert}
        <SheetButton label="End the notice" onPress={() => send('end')} disabled={isBusy} />
        <SheetButton quiet label="Keep it" onPress={() => send('dismiss')} disabled={isBusy} />
      </View>
    );
  }
  return (
    <View style={reviewCard.card}>
      <Text style={reviewCard.name} accessibilityRole="header">{trail.name}</Text>
      <Text style={styles.about}>
        {notice ? 'This closure has changed.' : 'All or part of this trail is closed.'}{closure.names !== '' && ` ${closure.source} calls it ${closure.names}.`} Our trail is {formatMiles(trail.length_m)} long.
      </Text>
      {closure.words !== '' && <Text style={styles.words}>“{closure.words}”</Text>}
      {link}
      {notice && (
        <>
          <Text style={styles.label}>What hikers read now</Text>
          <TrailNotices isOpen notices={[notice]} />
        </>
      )}
      {others.length > 0 && (
        <>
          <Text style={styles.label}>Other notices on this trail</Text>
          <TrailNotices isOpen notices={others} />
        </>
      )}
      <NoticeForm
        initial={toDraft(closure)}
        hasLink={false}
        label={notice ? 'Change the notice' : 'Publish'}
        onSave={(fields) => {
          setError(null);
          return new Promise<void>((resolve, reject) => {
            run(() => post('publish', fields).then(resolve, reject));
          });
        }}
        isBusy={isBusy}
      >
        {alert}
        <SheetButton quiet label={notice ? 'Leave the notice as it is' : 'Dismiss'} onPress={() => send('dismiss')} disabled={isBusy} />
      </NoticeForm>
    </View>
  );
}

const styles = StyleSheet.create({
  about: { fontSize: 14, lineHeight: 20, color: Colors.textSecondary, marginBottom: 12 },
  words: { fontSize: 14, lineHeight: 21, color: Colors.text, fontStyle: 'italic' },
  link: { minHeight: 44, justifyContent: 'center', paddingVertical: 8, marginBottom: 8 },
  linkText: { fontSize: 13, color: Colors.primary },
  label: { fontSize: 13, color: Colors.textSecondary, marginBottom: 8 },
});
