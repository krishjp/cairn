import { useCallback, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { notify } from '../lib/dialogs';
import { saveJson } from '../lib/download';
import { useOneAtATime } from './useOneAtATime';

interface ExportState {
  status: 'none' | 'preparing' | 'ready' | 'failed';
  expires_at: string | null;
}

/** How often to look while the server is still preparing it. */
const LOOK_AGAIN_MS = 3000;

/** The server prepares a download in the background; this asks, watches and collects. */
export function useDataExport() {
  const { api } = useAuth();
  const { isBusy, run } = useOneAtATime();
  const [state, setState] = useState<ExportState>({ status: 'none', expires_at: null });

  useFocusEffect(
    useCallback(() => {
      let isCurrent = true;
      let timer: ReturnType<typeof setTimeout>;
      const look = () =>
        api<ExportState>('/users/me/export/status')
          .then((found) => {
            if (!isCurrent) return;
            setState(found);
            if (found.status === 'preparing') timer = setTimeout(look, LOOK_AGAIN_MS);
          })
          // Offline or signed out: the row still asks, and says why if that fails
          .catch(() => {});
      look();
      return () => {
        isCurrent = false;
        clearTimeout(timer);
      };
    }, [api, state.status === 'preparing'])
  );

  const press = () =>
    run(async () => {
      try {
        if (state.status === 'ready') {
          await saveJson('ometto-data.json', await api('/users/me/export', { timeoutMs: 120_000 }));
        } else {
          setState(await api<ExportState>('/users/me/export', { method: 'POST' }));
        }
      } catch (e: any) {
        notify("Couldn't download your data", e.message);
      }
    });

  const until = state.expires_at ? new Date(state.expires_at).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '';
  const label = {
    none: 'Download my data',
    preparing: 'Preparing your data. Come back any time',
    ready: `Save my data (ready until ${until})`,
    failed: "Couldn't prepare your data. Try again",
  }[state.status];

  return { label, press, isBusy: isBusy || state.status === 'preparing' };
}
