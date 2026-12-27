import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Animated, StyleSheet, Text } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { removeSaved, saveTrail, shareOf, subscribe } from '../lib/offline/download';
import { sizeOf } from '../lib/offline/area';
import { readSaved } from '../lib/offline/saved';
import type { TrailSections } from '../lib/sections';
import { LoadingBar } from './LoadingBar';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { TrailAction } from './TrailActions';

/** Keeps a trail on the phone for when there is no connection. */
export function SaveOffline({ trail, onRemoved }: { trail: any; onRemoved?: () => void }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [saved, setSaved] = useState(() => readSaved(trail.id));
  const [error, setError] = useState<string | null>(null);
  // Also one that was started before this screen opened
  const share = useSyncExternalStore(subscribe, () => shareOf(trail.id));
  const isSaving = isBusy || share !== null;
  const progress = useRef(new Animated.Value(share ?? 0)).current;
  useEffect(() => {
    setSaved(readSaved(trail.id)); // Also counts off the parts
    if (share !== null) Animated.timing(progress, { toValue: share, duration: 200, useNativeDriver: true }).start();
  }, [share, trail.id, progress]);

  const done = saved?.parts.filter((part) => part.isDone).length ?? 0;
  const total = saved?.parts.length ?? 0;
  const isComplete = total > 0 && done === total;

  const save = () =>
    run(async () => {
      setError(null);
      progress.setValue(0);
      try {
        // An imported route is only on this phone
        const own = trail.planned ? readSaved(trail.id) : null;
        const { line, points } = own ?? (await api<TrailSections>(`/routes/${trail.id}/sections`));
        const gpx = own ? own.gpx : await api<string>(`/routes/${trail.id}/gpx`, { asText: true });
        // Other people's reviews and ratings stay off the phone
        const { reviews, hiker_photos, personal_rating, circle_avg, global_rating, ...details } = trail;
        await saveTrail(details, line, points, gpx);
        setSaved(readSaved(trail.id));
      } catch {
        setSaved(readSaved(trail.id));
        setError("Couldn't finish saving. Check your connection and try again.");
        setIsOpen(true);
      }
    });

  // Its button is in a sheet that already says what goes, so nothing more is asked
  const remove = () => {
    setIsOpen(false);
    return run(async () => {
      await removeSaved(trail.id);
      setSaved(null);
      onRemoved?.();
    });
  };

  const [isOpen, setIsOpen] = useState(false);
  const label = isSaving ? (total > 1 ? `Part ${Math.min(done + 1, total)} of ${total}` : 'Saving') : isComplete ? 'Saved' : total ? 'Finish' : 'Save';
  const megabytes = Math.round((saved?.parts ?? []).reduce((sum, part) => sum + sizeOf(part.bounds).mb, 0));

  return (
    <>
      <TrailAction
        icon={isComplete ? 'arrow-down-circle' : 'arrow-down-circle-outline'}
        isOn={isComplete}
        label={label}
        // Once there is something on the phone, its details come first
        onPress={() => (isComplete || isSaving ? setIsOpen(true) : save())}
      >
        {isSaving && <LoadingBar progress={progress} style={styles.bar} />}
      </TrailAction>
      <Sheet visible={isOpen} title="offline" onClose={() => setIsOpen(false)}>
        {isSaving && <Text style={sheetStyles.sub}>Saving. You can leave this page; if the app closes, it carries on when you open it again.</Text>}
        {total > 1 && !isComplete && <Text style={sheetStyles.sub}>This trail is long: its map is about {megabytes} MB.</Text>}
        {saved && !isSaving && !trail.planned && <Text style={sheetStyles.sub}>Details saved {new Date(saved.savedAt).toLocaleDateString()}. Alerts may change after that.</Text>}
        {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
        {!isSaving && !isComplete && <SheetButton label={total ? 'Finish saving' : 'Save for offline'} onPress={save} />}
        {saved && trail.planned && <Text style={sheetStyles.sub}>This route was imported, so removing it deletes Cairn's only copy.</Text>}
        {saved && <SheetButton label="Remove from this phone" quiet onPress={remove} />}
      </Sheet>
    </>
  );
}

const styles = StyleSheet.create({
  bar: { width: 28 },
});
