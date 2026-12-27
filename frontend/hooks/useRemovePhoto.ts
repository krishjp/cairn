import { useAuth } from '../context/AuthContext';
import type { Photo } from '../components/PhotoViewer';
import { confirm, notify } from '../lib/dialogs';

/** Asks first, then takes a photo off the hiker's own review. */
export function useRemovePhoto(onRemoved: () => void) {
  const { api } = useAuth();
  return async (photo: Photo) => {
    if (!(await confirm('Remove this photo?', "It can't be brought back.", 'Remove'))) return;
    try {
      await api(`/photos/${photo.id}`, { method: 'DELETE' });
      onRemoved();
    } catch (e: any) {
      notify("Couldn't remove it", e.message);
    }
  };
}
