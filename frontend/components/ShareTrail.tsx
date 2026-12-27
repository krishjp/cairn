import React, { useState } from 'react';
import { Platform, Share, Text } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { saveGpx } from '../lib/download';
import { readSaved } from '../lib/offline/saved';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { TrailAction } from './TrailActions';

/** Where the website is. Without one, a phone can only share a link that opens the app. */
const SITE_URL = process.env.EXPO_PUBLIC_SITE_URL;

function linkTo(id: number) {
  if (Platform.OS === 'web') return `${window.location.origin}/route/${id}`;
  return SITE_URL ? `${SITE_URL}/route/${id}` : `cairn-app://route/${id}`;
}

/** A trail as a link, or as a GPX file for another app. A saved trail needs no connection for the file. */
export function ShareOptions({ id, name }: { id: number; name: string }) {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [message, setMessage] = useState<string | null>(null);

  const attempt = (action: () => Promise<unknown>, failure: string) =>
    run(async () => {
      setMessage(null);
      try {
        await action();
      } catch {
        setMessage(failure);
      }
    });

  const sendFile = () =>
    attempt(async () => saveGpx(name, readSaved(id)?.gpx ?? (await api<string>(`/routes/${id}/gpx`, { asText: true }))), "Couldn't export the route.");

  const sendLink = () =>
    attempt(async () => {
      if (Platform.OS === 'web') {
        await navigator.clipboard.writeText(linkTo(id));
        setMessage('Link copied.');
      } else {
        await Share.share(Platform.OS === 'ios' ? { url: linkTo(id) } : { message: linkTo(id) });
      }
    }, "Couldn't share the link.");

  return (
    <>
      <Text style={sheetStyles.sub}>{name}</Text>
      {/* An imported route is only on this phone, so there is nothing to link to */}
      {id > 0 && <SheetButton label="Link" onPress={sendLink} disabled={isBusy} />}
      <SheetButton label="GPX file" quiet={id > 0} onPress={sendFile} disabled={isBusy} />
      {message && <Text style={sheetStyles.sub} accessibilityRole="alert">{message}</Text>}
    </>
  );
}

/** A button in a trail's bar that opens the ways to share it. */
export function ShareTrail({ id, name }: { id: number; name: string }) {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <>
      <TrailAction icon="share-outline" label="Share" caption="Share" onPress={() => setIsOpen(true)} />
      <Sheet visible={isOpen} title="share" onClose={() => setIsOpen(false)}>
        <ShareOptions id={id} name={name} />
      </Sheet>
    </>
  );
}
