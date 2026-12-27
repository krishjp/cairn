import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { notify } from '../lib/dialogs';

/** Puts a trail on the list of trails to hike, or takes it off. */
export function useBookmark(id: number | undefined, isBookmarked: boolean) {
  const { api } = useAuth();
  const { run } = useOneAtATime();
  // What was chosen here, else what the server said
  const [chosen, setChosen] = useState<{ id: number; isOn: boolean } | null>(null);
  const isOn = chosen && chosen.id === id ? chosen.isOn : isBookmarked;

  const toggle = () =>
    run(async () => {
      try {
        const { status } = await api<{ status: string }>(`/routes/bookmark/${id}`, { method: 'POST' });
        setChosen({ id: id!, isOn: status === 'bookmarked' });
      } catch {
        notify("Couldn't save", 'Check your connection and try again.');
      }
    });

  return { isOn, toggle };
}
