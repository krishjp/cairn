import React, { useState } from 'react';
import { Text } from 'react-native';
import { useAuth } from '../context/AuthContext';
import { confirm, notify } from '../lib/dialogs';
import type { MenuItem } from './MoreMenu';
import { SheetButton, sheetStyles } from './Sheet';

const REASONS = [
  ['offensive', 'Offensive or inappropriate'],
  ['harassment', 'Harassment or bullying'],
  ['spam', 'Spam or misleading'],
  ['dangerous', 'Dangerous or illegal'],
  ['other', 'Something else'],
] as const;

interface Target {
  userId: string;
  name: string;
  /** Set to report a hike with its review and photos, rather than the person. */
  activityId?: string;
}

/** The second step of a menu: why, then thanks. */
function ReportReasons({ userId, activityId }: Target) {
  const { api } = useAuth();
  const [state, setState] = useState<'asking' | 'sending' | 'sent'>('asking');
  const [error, setError] = useState<string | null>(null);

  const send = async (reason: string) => {
    setState('sending');
    setError(null);
    try {
      await api('/reports', { method: 'POST', body: activityId ? { activity_id: activityId, reason } : { user_id: userId, reason } });
      setState('sent');
    } catch (e: any) {
      setError(e.message);
      setState('asking');
    }
  };

  if (state === 'sent') return <Text style={sheetStyles.sub}>Thanks. We’ll look at it, and they won’t know who reported it.</Text>;
  return (
    <>
      <Text style={sheetStyles.sub}>What’s wrong with it?</Text>
      {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
      {REASONS.map(([reason, label]) => (
        <SheetButton key={reason} label={label} quiet disabled={state === 'sending'} onPress={() => send(reason)} />
      ))}
    </>
  );
}

/** Report and block, for the three dots on what someone else posted. */
export function useModerationItems() {
  const { api } = useAuth();
  return (target: Target, onBlocked: () => void): MenuItem[] => [
    { label: 'Report', page: <ReportReasons key={target.activityId ?? target.userId} {...target} /> },
    {
      label: 'Block',
      isDestructive: true,
      onPress: async () => {
        const warning = 'Neither of you will see the other’s profile, reviews or photos, and you’ll stop following each other. They aren’t told.';
        if (!(await confirm(`Block ${target.name}?`, warning, 'Block'))) return;
        try {
          await api(`/blocks/${target.userId}`, { method: 'POST' });
          onBlocked();
        } catch (e: any) {
          notify('Couldn’t block them', e.message);
        }
      },
    },
  ];
}
