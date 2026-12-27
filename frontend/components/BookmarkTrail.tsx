import React, { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { notify } from '../lib/dialogs';
import { TrailAction } from './TrailActions';

/** Puts a trail on the list of trails to hike, or takes it off. */
export function BookmarkTrail({ id, isBookmarked }: { id: number; isBookmarked: boolean }) {
  const { api } = useAuth();
  const { run } = useOneAtATime();
  const [isOn, setIsOn] = useState(isBookmarked);

  const toggle = () =>
    run(async () => {
      try {
        const { status } = await api<{ status: string }>(`/routes/bookmark/${id}`, { method: 'POST' });
        setIsOn(status === 'bookmarked');
      } catch {
        notify("Couldn't save", 'Check your connection and try again.');
      }
    });

  return (
    <TrailAction
      icon={isOn ? 'bookmark' : 'bookmark-outline'}
      label={isOn ? 'Remove from want to hike' : 'Want to hike'}
      isOn={isOn}
      caption="To hike"
      onPress={toggle}
    />
  );
}
