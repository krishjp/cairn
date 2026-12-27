import React, { useCallback, useState } from 'react';
import { Linking, RefreshControl, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { Redirect, router, useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ClosureReview } from '../../components/ClosureReview';
import { LoadError } from '../../components/LoadError';
import { LoadingBar } from '../../components/LoadingBar';
import { NoticeForm } from '../../components/NoticeForm';
import { PeopleHeader, peopleStyles, SearchField } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Sheet, SheetButton, sheetStyles } from '../../components/Sheet';
import { TrailFacts } from '../../components/TrailFacts';
import { Colors } from '../../constants/Colors';
import { DISMISS_KEYBOARD, Radius, Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { useOneAtATime } from '../../hooks/useOneAtATime';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';
import { useTopOnChange } from '../../hooks/useTopOnChange';
import { useTrailSearch } from '../../hooks/useTrailSearch';
import { daysAgo } from '../../lib/date';
import { confirm, notify } from '../../lib/dialogs';
import { AdminNotice, ClosureSuggestion, dayText, groupNotices, noticeSource, noticeTitle, toDraft, toFields } from '../../lib/notices';

type Trail = AdminNotice['trail'];

/** Where admins answer the closures that parks publish, and keep the notices on trails up to date. */
export default function TrailNoticesScreen() {
  const { api, user } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('Trail notices');
  const [notices, setNotices] = useState<AdminNotice[] | null>(null);
  const [closures, setClosures] = useState<{ total: number; items: ClosureSuggestion[] }>({ total: 0, items: [] });
  const [hasError, setHasError] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isAdding, setIsAdding] = useState(false);
  const [editing, setEditing] = useState<AdminNotice | null>(null);

  const load = useCallback(
    () =>
      Promise.all([
        api<{ total: number; items: ClosureSuggestion[] }>('/admin/closures', { query: { limit: 1 } }),
        api<AdminNotice[]>('/admin/notices'),
      ])
        .then(([waiting, all]) => {
          setClosures(waiting);
          setNotices(all);
          setHasError(false);
        })
        .catch(() => setHasError(true)),
    [api]
  );
  useFocusEffect(
    useCallback(() => {
      if (user?.isAdmin) load();
    }, [load, user?.isAdmin])
  );
  useReloadWhenBack(hasError, load);
  const closure = closures.items[0];
  const scroller = useTopOnChange(closure ? `${closure.id}-${closure.version}` : '');

  if (!user?.isAdmin) return <Redirect href="/dashboard" />;

  const refresh = () => {
    setIsRefreshing(true);
    load().finally(() => setIsRefreshing(false));
  };
  const closeAndLoad = async () => {
    setIsAdding(false);
    setEditing(null);
    await load();
  };

  return (
    <Screen edges={SCROLL_EDGES}>
      <PeopleHeader word="trail notices" definition="closures, cautions and permits" />
      <PageScroll
        ref={scroller}
        contentContainerStyle={[peopleStyles.scrollContent, { paddingBottom: insets.bottom + Spacing.section }]}
        keyboardShouldPersistTaps="handled" keyboardDismissMode={DISMISS_KEYBOARD} automaticallyAdjustKeyboardInsets
        refreshControl={<RefreshControl refreshing={isRefreshing} onRefresh={refresh} tintColor={Colors.primary} colors={[Colors.primary]} />}
      >
        {hasError ? (
          <LoadError message="Couldn't load the notices." onRetry={load} />
        ) : !notices ? (
          <LoadingBar style={styles.loading} />
        ) : (
          <>
            {closure && (
              <View style={styles.group}>
                <Text style={sheetStyles.sub}>
                  {closures.total > 1 ? `${closures.total} closures from parks to answer. This one has waited longest.` : 'A closure from a park to answer.'}
                </Text>
                <ClosureReview key={`${closure.id}-${closure.version}`} closure={closure} onDone={load} />
              </View>
            )}
            <SheetButton quiet={!!closure} label="Add a notice" onPress={() => setIsAdding(true)} />
            {notices.length === 0 && <Text style={peopleStyles.emptyText}>No trail has a notice.</Text>}
            {groupNotices(notices).map((group) => (
              <View key={group.title} style={styles.group}>
                <Text style={styles.groupTitle} accessibilityRole="header">{group.title}</Text>
                {group.notices.map((notice) => (
                  <NoticeCard key={notice.id} notice={notice} onEdit={() => setEditing(notice)} onDone={load} />
                ))}
              </View>
            ))}
          </>
        )}
      </PageScroll>
      {isAdding && <AddNotice onClose={() => setIsAdding(false)} onDone={closeAndLoad} />}
      {editing && <EditNotice notice={editing} onClose={() => setEditing(null)} onDone={closeAndLoad} />}
    </Screen>
  );
}

function NoticeCard({ notice, onEdit, onDone }: { notice: AdminNotice; onEdit: () => void; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const send = (action: 'checked' | 'end') =>
    run(async () => {
      try {
        await api(`/admin/notices/${notice.id}/${action}`, { method: 'POST' });
      } catch (e: any) {
        notify("Couldn't save that", e.message);
        return;
      }
      await onDone();
    });
  const end = async () => {
    if (await confirm('End this notice?', `Hikers will no longer see it on ${notice.trail.name}.`, 'End it')) send('end');
  };

  return (
    <View style={styles.card}>
      <TouchableOpacity style={styles.trail} onPress={() => router.push(`/route/${notice.trail.id}`)} accessibilityRole="link">
        <Text style={styles.trailName}>{notice.trail.name}</Text>
      </TouchableOpacity>
      <Text style={styles.title}>{noticeTitle(notice)}</Text>
      {!notice.is_shown && !notice.is_over && notice.start_on && <Text style={styles.detail}>From {dayText(notice.start_on)}</Text>}
      <Text style={styles.text}>{notice.text}</Text>
      <TouchableOpacity style={styles.link} onPress={() => Linking.openURL(notice.source_url)} accessibilityRole="link">
        <Text style={styles.linkText}>{noticeSource(notice)}</Text>
      </TouchableOpacity>
      {notice.seen_on && <Text style={styles.detail}>The park&apos;s map data last had this closure on {dayText(notice.seen_on)}.</Text>}
      <View style={styles.buttons}>
        {!notice.is_over && <SheetButton quiet={!notice.is_due} label="I checked the page today" onPress={() => send('checked')} disabled={isBusy} />}
        <SheetButton quiet label="Edit" onPress={onEdit} disabled={isBusy} />
        <SheetButton quiet label="End" onPress={end} disabled={isBusy} />
      </View>
    </View>
  );
}

/** Saves one at a time, and tells the form if that failed. */
function useSave(onDone: () => Promise<void>) {
  const { isBusy, run } = useOneAtATime();
  const save = (send: () => Promise<unknown>) =>
    new Promise<void>((resolve, reject) => {
      run(() => send().then(onDone).then(resolve, reject));
    });
  return { isBusy, save };
}

function EditNotice({ notice, onClose, onDone }: { notice: AdminNotice; onClose: () => void; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, save } = useSave(onDone);
  // The day it was checked stays: that has a button of its own
  const send = (fields: ReturnType<typeof toFields>) =>
    save(() => api(`/admin/notices/${notice.id}`, { method: 'PUT', body: { ...fields, checked_on: notice.checked_on } }));
  return (
    <Sheet visible title="Edit notice" onClose={onClose}>
      <Text style={sheetStyles.sub}>{notice.trail.name}</Text>
      <NoticeForm initial={toDraft(notice)} label="Save" onSave={send} isBusy={isBusy} />
    </Sheet>
  );
}

function AddNotice({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<void> }) {
  const { api } = useAuth();
  const { isBusy, save } = useSave(onDone);
  const search = useTrailSearch();
  const [trail, setTrail] = useState<Trail | null>(null);

  if (trail) {
    const send = (fields: ReturnType<typeof toFields>) =>
      save(() => api(`/admin/trails/${trail.id}/notices`, { method: 'POST', body: { ...fields, checked_on: daysAgo(0) } }));
    return (
      <Sheet visible title="Add a notice" onClose={onClose} onBack={() => setTrail(null)}>
        <Text style={sheetStyles.sub}>{trail.name}. Read the official page first: the notice says it was checked today.</Text>
        <NoticeForm initial={toDraft()} label="Publish" onSave={send} isBusy={isBusy} />
      </Sheet>
    );
  }
  return (
    <Sheet visible title="Which trail?" onClose={onClose}>
      <View style={styles.search}>
        <SearchField placeholder="Search trails" value={search.query} onChangeText={search.search} isSearching={search.isSearching} />
      </View>
      {search.hasNoResults && <Text style={sheetStyles.sub}>No trails found.</Text>}
      {search.hasError && <LoadError message="Couldn't search trails." onRetry={() => search.search(search.query)} />}
      {search.results.map((result) => (
        <TouchableOpacity key={result.id} style={styles.result} onPress={() => setTrail({ id: result.id, name: result.name })} accessibilityRole="button">
          <Text style={styles.trailName}>{result.name}</Text>
          <TrailFacts trail={result} />
        </TouchableOpacity>
      ))}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  loading: { marginTop: 40 },
  group: { gap: Spacing.gap, marginBottom: Spacing.section },
  groupTitle: { fontSize: 14, color: Colors.textSecondary },
  card: { paddingHorizontal: Spacing.card, paddingBottom: 8, borderWidth: 1, borderColor: Colors.border, borderRadius: Radius.card, backgroundColor: Colors.surface },
  trail: { minHeight: 44, justifyContent: 'center', paddingTop: 8 },
  trailName: { fontSize: 18, color: Colors.text },
  title: { fontSize: 15, fontWeight: '600', color: Colors.text },
  text: { fontSize: 14, lineHeight: 21, color: Colors.textSecondary, marginTop: 4 },
  detail: { fontSize: 13, color: Colors.textSecondary, marginTop: 2 },
  link: { minHeight: 44, justifyContent: 'center', paddingVertical: 8 },
  linkText: { fontSize: 13, color: Colors.primary },
  buttons: { marginTop: 8 },
  // The field brings the side margins of a screen, which a sheet has already
  search: { marginHorizontal: -Spacing.screen },
  result: { minHeight: 56, justifyContent: 'center', paddingVertical: 8, borderTopWidth: 1, borderTopColor: Colors.border },
});
