import React, { useState } from 'react';
import { Text } from 'react-native';
import { router } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { notify } from '../lib/dialogs';
import { keepTrail } from '../lib/offline/keep';
import { readSaved } from '../lib/offline/saved';
import { guideOf, setPendingGuide } from '../lib/recorder/guideData';
import { getStore } from '../lib/recorder/task';
import type { TrailSections } from '../lib/sections';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { TrailAction } from './TrailActions';
import { DEVICE } from '../lib/device';

interface Props {
  trail: any;
  /** The trail's line and places, if the page has them already. */
  drawn?: Pick<TrailSections, 'line' | 'points'> | null;
}

/** Sets out on a trail: offers to save it first, then opens the recorder to follow it. */
export function StartHike({ trail, drawn }: Props) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [isAsking, setIsAsking] = useState(false);

  const isKept = () => {
    const saved = readSaved(trail.id);
    // Saved, or on its way
    return !!saved && saved.parts.every((part) => part.isDone || part.isStarted);
  };

  const open = () =>
    run(async () => {
      setIsAsking(false);
      try {
        const { line, points } = drawn ?? readSaved(trail.id) ?? (await api<TrailSections>(`/routes/${trail.id}/sections`));
        setPendingGuide(guideOf(trail, line, points));
        router.push('/record');
      } catch {
        notify("Couldn't get the trail", 'Check your connection, or record without a trail from the front page.');
      }
    });

  const start = () => {
    // One hike at a time: the one under way is shown instead
    if (getStore().active()) return router.push('/record');
    if (isKept()) return open();
    setIsAsking(true);
  };

  const downloadAndStart = () => {
    // Carries on behind the hike, and after the app is closed
    keepTrail(trail, api).catch(() => notify("The trail isn't saved yet", 'Its map may not show without signal. You can save it from the trail page.'));
    open();
  };

  return (
    <>
      <TrailAction icon="footsteps" label="Start" isMain onPress={start} disabled={isBusy} />
      <Sheet visible={isAsking} title="save first?" onClose={() => setIsAsking(false)}>
        <Text style={sheetStyles.sub}>Signal is often patchy on the trail. Downloading keeps {trail.name} and its map on this {DEVICE}.</Text>
        <SheetButton label="Download and start" onPress={downloadAndStart} />
        <SheetButton label="Start without downloading" quiet onPress={open} />
      </Sheet>
    </>
  );
}
