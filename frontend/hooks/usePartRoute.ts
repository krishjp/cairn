import { useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { Part, pickedName, Section } from '../lib/sections';

/** Turns the part someone picked into a route id, adding the section if it's new. */
export function usePartRoute() {
  const { api } = useAuth();
  return useCallback(
    async (trailId: number, part: Part): Promise<number> => {
      if ('id' in part) return part.id;
      // Asking for a stretch that exists returns the existing section, so retrying is safe
      const { section } = await api<{ section: Section }>(`/routes/${trailId}/sections`, {
        method: 'POST',
        body: { start_m: part.start_m, end_m: part.end_m, name: pickedName(part) },
      });
      return section.id;
    },
    [api]
  );
}
